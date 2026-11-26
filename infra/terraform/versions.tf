# Production design for DentaVoice on AWS (documented, not deployed).
# Every service used here is on the AWS HIPAA Eligible Services Reference
# (see docs/compliance/baa-plan.md). Accept the AWS BAA in AWS Artifact before any PHI.
terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  # Remote state: an encrypted, versioned S3 bucket per environment.
  # backend "s3" {}
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      project     = "dentavoice"
      environment = var.environment
      data_class  = "phi"
    }
  }
}
