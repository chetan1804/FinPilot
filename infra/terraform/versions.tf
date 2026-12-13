terraform {
  required_version = ">= 1.6"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.14"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Remote state: create the bucket once, then `terraform init -backend-config="bucket=<name>"`.
  backend "gcs" {
    prefix = "netfinmantra"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
