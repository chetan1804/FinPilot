locals {
  network = {
    network    = google_compute_network.main.id
    subnetwork = google_compute_subnetwork.run.id
  }
  backend_env = {
    ENV               = "prod"
    LOG_JSON          = "true"
    LOG_LEVEL         = "INFO"
    MODEL_PROFILE     = var.model_profile
    VERTEXAI_PROJECT  = var.project_id
    VERTEXAI_LOCATION = var.vertex_location
    RERANK_PROVIDER   = "fastembed"
    CORS_ORIGINS      = "[]" # browsers only talk to the web BFF (same origin)
    # sign-up: the API refuses to start in prod with "open" (ADR-0027)
    REGISTRATION           = var.registration
    REGISTRATION_ALLOWLIST = jsonencode(var.registration_allowlist)
  }
  demo_secret_name = "demo-password" # a Secret Manager name, not a password value
  migrate_steps = ["python -m app.scripts.bootstrap_db", "python -m app.scripts.ingest_kb --embed-missing"]
  backend_secrets = {
    DATABASE_URL          = "database-url"
    DATABASE_READONLY_URL = "database-readonly-url"
    REDIS_URL             = "redis-url"
    JWT_SECRET            = "jwt-secret"
  }
}

# ------------------------------------------------------------------ api

resource "google_cloud_run_v2_service" "api" {
  name                = "${var.name}-api"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL" # web BFF, MCP over HTTP and API tokens
  deletion_protection = false

  template {
    service_account                  = google_service_account.workload["api"].email
    max_instance_request_concurrency = 40
    timeout                          = "300s" # long SSE chat turns

    scaling {
      min_instance_count = var.api_min_instances
      max_instance_count = var.api_max_instances
    }

    vpc_access {
      network_interfaces {
        network    = local.network.network
        subnetwork = local.network.subnetwork
      }
      egress = "PRIVATE_RANGES_ONLY"
    }

    containers {
      image = var.api_image

      ports {
        container_port = 8000
      }

      resources {
        limits            = { cpu = "2", memory = "2Gi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = local.backend_env
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = merge(local.backend_secrets, { METRICS_TOKEN = "metrics-token" })
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.app[env.value].secret_id
              version = "latest"
            }
          }
        }
      }

      startup_probe {
        http_get {
          path = "/healthz"
        }
        period_seconds    = 5
        failure_threshold = 24
      }

      liveness_probe {
        http_get {
          path = "/healthz"
        }
        period_seconds = 30
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }

  depends_on = [google_secret_manager_secret_iam_member.access, google_secret_manager_secret_version.app]
}

# ------------------------------------------------------------------ worker (ARQ)

resource "google_cloud_run_v2_service" "worker" {
  name                = "${var.name}-worker"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_INTERNAL_ONLY" # health probe only; nobody may invoke it
  deletion_protection = false

  template {
    service_account = google_service_account.workload["worker"].email

    scaling {
      min_instance_count = 1 # always one consumer for the job queue and cron
      max_instance_count = 3
    }

    vpc_access {
      network_interfaces {
        network    = local.network.network
        subnetwork = local.network.subnetwork
      }
      egress = "PRIVATE_RANGES_ONLY"
    }

    containers {
      image   = var.api_image
      command = ["python", "-m", "app.workers.cloudrun"]

      ports {
        container_port = 8080
      }

      resources {
        limits   = { cpu = "1", memory = "2Gi" }
        cpu_idle = false # CPU always allocated: the worker runs without incoming requests
      }

      dynamic "env" {
        for_each = local.backend_env
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.backend_secrets
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.app[env.value].secret_id
              version = "latest"
            }
          }
        }
      }

      liveness_probe {
        http_get {
          path = "/healthz"
        }
        period_seconds = 30
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }

  depends_on = [google_secret_manager_secret_iam_member.access, google_secret_manager_secret_version.app]
}

# ------------------------------------------------------------------ web (Next.js BFF)

resource "google_cloud_run_v2_service" "web" {
  name                = "${var.name}-web"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.workload["web"].email
    timeout         = "300s"

    scaling {
      min_instance_count = 0
      max_instance_count = 10
    }

    containers {
      image = var.web_image

      ports {
        container_port = 3000
      }

      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }

      env {
        name  = "FINPILOT_API_URL"
        value = google_cloud_run_v2_service.api.uri
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }
}

resource "google_cloud_run_v2_service_iam_member" "public" {
  for_each = var.allow_public_access ? toset(["api", "web"]) : toset([])
  name     = each.value == "api" ? google_cloud_run_v2_service.api.name : google_cloud_run_v2_service.web.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# ------------------------------------------------------------------ migrate job

resource "google_cloud_run_v2_job" "migrate" {
  name                = "${var.name}-migrate"
  location            = var.region
  deletion_protection = false

  template {
    template {
      service_account = google_service_account.workload["migrate"].email
      max_retries     = 1
      timeout         = "900s"

      vpc_access {
        network_interfaces {
          network    = local.network.network
          subnetwork = local.network.subnetwork
        }
        egress = "PRIVATE_RANGES_ONLY"
      }

      containers {
        image = var.api_image
        # roles + migrations, the curated knowledge base, then (optionally) the demo personas;
        # each step is idempotent, so the job runs on every deploy
        command = ["sh", "-c", join(" && ", concat(local.migrate_steps, var.seed_demo ? ["python -m app.scripts.seed --if-empty"] : []))]

        dynamic "env" {
          for_each = local.backend_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = merge(local.backend_secrets, {
            DATABASE_ADMIN_URL = "database-admin-url"
            SEED_DEMO_PASSWORD = local.demo_secret_name
          })
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = google_secret_manager_secret.app[env.value].secret_id
                version = "latest"
              }
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }

  depends_on = [google_secret_manager_secret_iam_member.access, google_secret_manager_secret_version.app]
}
