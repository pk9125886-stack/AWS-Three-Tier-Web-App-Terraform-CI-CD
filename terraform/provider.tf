terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # ---------------------------------------------------------------------------
  # Remote State Backend (Commented out for easy local testing first)
  # ---------------------------------------------------------------------------
  # Before using GitHub Actions CI/CD in a real workflow, uncomment this block
  # after creating an S3 bucket (with versioning & encryption enabled).
  #
  # Note: Terraform >= 1.10 supports native S3 state locking via `use_lockfile = true`.
  # For older Terraform versions, create a DynamoDB table (partition key: LockID)
  # and replace `use_lockfile = true` with `dynamodb_table = "your-lock-table"`.
  #
  # backend "s3" {
  #   bucket       = "YOUR_UNIQUE_TF_STATE_BUCKET_NAME"
  #   key          = "aws-three-tier-webapp/terraform.tfstate"
  #   region       = "us-east-1"
  #   encrypt      = true
  #   use_lockfile = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}
