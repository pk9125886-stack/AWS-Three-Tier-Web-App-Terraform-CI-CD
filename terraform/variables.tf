variable "aws_region" {
  description = "AWS region where all resources will be deployed."
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Prefix used for naming AWS resources."
  type        = string
  default     = "three-tier-app"
}

variable "environment" {
  description = "Deployment environment label (e.g., dev, staging, prod)."
  type        = string
  default     = "dev"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC."
  type        = string
  default     = "10.0.0.0/16"
}

variable "app_port" {
  description = "TCP port the Flask/Gunicorn container listens on."
  type        = number
  default     = 5000
}

variable "container_image_uri" {
  description = "Full ECR image URI (e.g., 123456789012.dkr.ecr.us-east-1.amazonaws.com/three-tier-app:latest)."
  type        = string
}

variable "ec2_instance_type" {
  description = "EC2 instance type for the Auto Scaling Group (t3.micro is Free Tier eligible in supported regions)."
  type        = string
  default     = "t3.micro"
}

variable "asg_min_size" {
  description = "Minimum number of EC2 instances in the Auto Scaling Group."
  type        = number
  default     = 1
}

variable "asg_desired_capacity" {
  description = "Desired number of EC2 instances in the Auto Scaling Group."
  type        = number
  default     = 2
}

variable "asg_max_size" {
  description = "Maximum number of EC2 instances in the Auto Scaling Group."
  type        = number
  default     = 3
}

variable "db_name" {
  description = "Initial PostgreSQL database name."
  type        = string
  default     = "appdb"
}

variable "db_username" {
  description = "Master username for the RDS PostgreSQL instance."
  type        = string
  default     = "appadmin"
}

variable "db_password" {
  description = "Master password for the RDS PostgreSQL instance. Supply via tfvars, TF_VAR_db_password, or GitHub Secrets — never hardcode."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.db_password) >= 8 && !can(regex("[/@\"'\\s]", var.db_password))
    error_message = "db_password must be at least 8 characters and must not contain '/', '@', quotes, or whitespace."
  }
}

variable "db_instance_class" {
  description = "RDS instance class (db.t3.micro is Free Tier eligible)."
  type        = string
  default     = "db.t3.micro"
}

variable "db_engine_version" {
  description = "PostgreSQL major engine version (AWS selects the latest supported minor version in your region)."
  type        = string
  default     = "16"
}

variable "db_allocated_storage" {
  description = "Allocated gp3 storage in GiB for RDS (20 GiB is Free Tier eligible)."
  type        = number
  default     = 20
}
