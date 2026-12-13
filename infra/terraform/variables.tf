variable "project_id" {
  description = "GCP project to deploy into."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run, Cloud SQL, Memorystore and Artifact Registry."
  type        = string
  default     = "asia-south1"
}

variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "netfinmantra"
}

variable "api_image" {
  description = "Initial API/worker image. CI deploys new images later; Terraform ignores image drift."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "web_image" {
  description = "Initial web image (see api_image)."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "model_profile" {
  description = "config/models.yaml profile. 'vertex' uses Vertex AI Gemini with the runtime service account: no API keys."
  type        = string
  default     = "vertex"
}

variable "vertex_location" {
  description = "Vertex AI location for the vertex model profile."
  type        = string
  default     = "asia-south1"
}

variable "db_tier" {
  description = "Cloud SQL machine tier."
  type        = string
  default     = "db-custom-1-3840"
}

variable "db_high_availability" {
  description = "REGIONAL (HA) instead of ZONAL Cloud SQL."
  type        = bool
  default     = false
}

variable "redis_memory_gb" {
  description = "Memorystore size."
  type        = number
  default     = 1
}

variable "api_min_instances" {
  description = "Warm API instances (0 = scale to zero, cold starts on first request)."
  type        = number
  default     = 0
}

variable "api_max_instances" {
  type    = number
  default = 10
}

variable "allow_public_access" {
  description = "Grant allUsers run.invoker on the web and API services (app-level auth still applies)."
  type        = bool
  default     = true
}

variable "registration" {
  description = "Who can sign up: allowlist (emails in registration_allowlist) or closed. The API refuses \"open\" in prod."
  type        = string
  default     = "allowlist"
  validation {
    condition     = contains(["allowlist", "closed"], var.registration)
    error_message = "registration must be allowlist or closed."
  }
}

variable "registration_allowlist" {
  description = "Emails (or \"@example.com\" for a whole domain) that may sign up."
  type        = list(string)
  default     = []
}

variable "seed_demo" {
  description = "Seed the synthetic demo personas (password in the demo-password secret, no admin)."
  type        = bool
  default     = true
}

variable "deletion_protection" {
  description = "Protect Cloud SQL from `terraform destroy`."
  type        = bool
  default     = true
}

variable "github_repository" {
  description = "owner/repo allowed to deploy through Workload Identity Federation. Empty disables WIF."
  type        = string
  default     = ""
}
