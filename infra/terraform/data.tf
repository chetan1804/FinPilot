# Postgres 16 (pgvector is a supported Cloud SQL extension) and Memorystore Redis.

resource "google_sql_database_instance" "main" {
  name                = "${var.name}-pg"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = var.deletion_protection

  settings {
    tier              = var.db_tier
    edition           = "ENTERPRISE"
    availability_type = var.db_high_availability ? "REGIONAL" : "ZONAL"
    disk_autoresize   = true

    ip_configuration {
      ipv4_enabled                                  = false
      private_network                               = google_compute_network.main.id
      enable_private_path_for_google_cloud_services = true
      ssl_mode                                      = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      start_time                     = "21:00" # 02:30 IST
    }

    insights_config {
      query_insights_enabled = true
    }

    database_flags {
      name  = "max_connections"
      value = "200"
    }
  }

  depends_on = [google_service_networking_connection.private_services]
}

resource "google_sql_database" "finpilot" {
  name     = "finpilot"
  instance = google_sql_database_instance.main.name
}

# Owner role: migrations, seeding, KB ingestion. The app and read-only roles (RLS-bound and
# Text-to-SQL) are created by `app.scripts.bootstrap_db` in the migrate job, with passwords from
# the secrets below.
resource "google_sql_user" "owner" {
  name     = "finpilot"
  instance = google_sql_database_instance.main.name
  password = random_password.db["owner"].result
}

resource "google_redis_instance" "main" {
  name                    = "${var.name}-redis"
  region                  = var.region
  tier                    = "BASIC"
  memory_size_gb          = var.redis_memory_gb
  redis_version           = "REDIS_7_2"
  authorized_network      = google_compute_network.main.id
  connect_mode            = "PRIVATE_SERVICE_ACCESS"
  auth_enabled            = true
  transit_encryption_mode = "DISABLED" # private network only; AUTH required

  depends_on = [google_service_networking_connection.private_services]
}
