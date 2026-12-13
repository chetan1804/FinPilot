# One service account per workload, each with only what it needs.

resource "google_service_account" "workload" {
  for_each     = toset(["api", "worker", "web", "migrate"])
  account_id   = "${var.name}-${each.key}"
  display_name = "FinPilot ${each.key}"
}

locals {
  backend_workloads = ["api", "worker", "migrate"]
  # which secrets each workload may read
  secret_access = {
    api     = ["database-url", "database-readonly-url", "redis-url", "jwt-secret", "metrics-token"]
    worker  = ["database-url", "database-readonly-url", "redis-url", "jwt-secret"]
    migrate = ["database-url", "database-readonly-url", "database-admin-url", "redis-url", "jwt-secret", "demo-password"]
  }
  secret_bindings = merge([
    for wl, names in local.secret_access : { for n in names : "${wl}/${n}" => { wl = wl, secret = n } }
  ]...)
}

resource "google_secret_manager_secret_iam_member" "access" {
  for_each  = local.secret_bindings
  secret_id = google_secret_manager_secret.app[each.value.secret].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.workload[each.value.wl].email}"
}

resource "google_project_iam_member" "backend" {
  for_each = {
    for pair in setproduct(local.backend_workloads, [
      "roles/cloudsql.client",
      "roles/aiplatform.user", # vertex model profile: Gemini via the runtime identity
      "roles/cloudtrace.agent",
      "roles/logging.logWriter",
      "roles/monitoring.metricWriter",
    ]) : "${pair[0]}/${pair[1]}" => { wl = pair[0], role = pair[1] }
  }
  project = var.project_id
  role    = each.value.role
  member  = "serviceAccount:${google_service_account.workload[each.value.wl].email}"
}

resource "google_project_iam_member" "web" {
  for_each = toset(["roles/logging.logWriter", "roles/monitoring.metricWriter"])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.workload["web"].email}"
}
