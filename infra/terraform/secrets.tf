resource "random_password" "db" {
  for_each = toset(["owner", "app", "readonly"])
  length   = 32
  special  = false
}

resource "random_password" "jwt" {
  length  = 48
  special = false
}

resource "random_password" "demo" {
  length  = 20
  special = false
}

resource "random_password" "metrics" {
  length  = 32
  special = false
}

locals {
  db_host = google_sql_database_instance.main.private_ip_address
  dsn = {
    for role, user in { owner = "finpilot", app = "finpilot_app", readonly = "finpilot_readonly" } :
    role => "postgresql+asyncpg://${user}:${random_password.db[role].result}@${local.db_host}:5432/finpilot?ssl=require"
  }
  secrets = {
    "database-url"          = local.dsn["app"]
    "database-readonly-url" = local.dsn["readonly"]
    "database-admin-url"    = local.dsn["owner"]
    "redis-url"             = "redis://:${google_redis_instance.main.auth_string}@${google_redis_instance.main.host}:${google_redis_instance.main.port}/0"
    "jwt-secret"            = random_password.jwt.result
    "metrics-token"         = random_password.metrics.result
    "demo-password"         = random_password.demo.result # demo personas' login (ADR-0027)
  }
}

resource "google_secret_manager_secret" "app" {
  for_each  = local.secrets
  secret_id = "${var.name}-${each.key}"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "app" {
  for_each    = local.secrets
  secret      = google_secret_manager_secret.app[each.key].id
  secret_data = each.value
}
