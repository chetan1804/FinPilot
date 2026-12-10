# Keyless CI/CD: GitHub Actions exchanges its OIDC token for a short-lived deployer identity.
# Only the configured repository (and only its main branch) can deploy.

locals {
  wif = var.github_repository != ""
}

resource "google_iam_workload_identity_pool" "github" {
  count                     = local.wif ? 1 : 0
  workload_identity_pool_id = "${var.name}-github"
  display_name              = "GitHub Actions"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  count                              = local.wif ? 1 : 0
  workload_identity_pool_id          = google_iam_workload_identity_pool.github[0].workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  display_name                       = "GitHub OIDC"

  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
  }
  attribute_condition = "assertion.repository == \"${var.github_repository}\" && assertion.ref == \"refs/heads/main\""

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account" "deployer" {
  count        = local.wif ? 1 : 0
  account_id   = "${var.name}-deployer"
  display_name = "FinPilot GitHub deployer"
}

resource "google_service_account_iam_member" "deployer_wif" {
  count              = local.wif ? 1 : 0
  service_account_id = google_service_account.deployer[0].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github[0].name}/attribute.repository/${var.github_repository}"
}

resource "google_project_iam_member" "deployer" {
  for_each = local.wif ? toset(["roles/run.developer"]) : toset([])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.deployer[0].email}"
}

resource "google_artifact_registry_repository_iam_member" "deployer_push" {
  count      = local.wif ? 1 : 0
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.deployer[0].email}"
}

# deploying a revision "acts as" its runtime service account
resource "google_service_account_iam_member" "deployer_act_as" {
  for_each           = local.wif ? google_service_account.workload : {}
  service_account_id = each.value.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deployer[0].email}"
}
