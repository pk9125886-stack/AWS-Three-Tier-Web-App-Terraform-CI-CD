# AWS Three-Tier Web App (Flask + Docker + Terraform + GitHub Actions)

A free-tier-friendly, production-style **Three-Tier Web Application** on AWS designed for cloud computing coursework, portfolio demos, and hands-on DevOps learning.

It deploys a containerized Python **Flask + Gunicorn** web app behind an **Application Load Balancer** across **two Availability Zones**, backed by a private **RDS PostgreSQL** database, fully automated with **Terraform** and **GitHub Actions**.

---

## Architecture Overview

```mermaid
flowchart TB
    User(["Internet User"]) -->|HTTP :80| ALB["Application Load Balancer<br/>(Public Subnets - AZ1 & AZ2)<br/>ALB Security Group"]
    ALB -->|HTTP :5000| EC2_1["EC2 t3.micro - Docker/Flask<br/>(Private App Subnet - AZ1)<br/>App Security Group"]
    ALB -->|HTTP :5000| EC2_2["EC2 t3.micro - Docker/Flask<br/>(Private App Subnet - AZ2)<br/>App Security Group"]
    EC2_1 -->|PostgreSQL :5432| RDS[("RDS PostgreSQL 16 (db.t3.micro)<br/>(Isolated DB Subnets - AZ1 & AZ2)<br/>DB Security Group")]
    EC2_2 -->|PostgreSQL :5432| RDS
    EC2_1 -.->|Outbound ECR / dnf / SSM| NAT["1x NAT Gateway (AZ1)<br/>(Cost-Saving Demo Setup)"]
    EC2_2 -.->|Outbound ECR / dnf / SSM| NAT
    NAT -.-> IGW["Internet Gateway"]
    IGW -.-> ECR["Amazon ECR & AWS Services"]
```

### Traffic & Security Flow
1. **Tier 1 — Presentation / Public Tier:** Two public subnets (`10.0.1.0/24`, `10.0.2.0/24`) host the internet-facing **ALB** (HTTP `:80` from `0.0.0.0/0`) and a single **NAT Gateway** for outbound app-tier traffic.
2. **Tier 2 — Application / Private Tier:** Two private subnets (`10.0.11.0/24`, `10.0.12.0/24`) run an **Auto Scaling Group** (`min=1`, `desired=2`, `max=3` on `t3.micro` with Amazon Linux 2023). Instances pull the Docker image from private **Amazon ECR** and accept traffic on port `5000` **only** from the ALB Security Group. No SSH port `22` is open — access is via **AWS SSM Session Manager**.
3. **Tier 3 — Data / Isolated Tier:** Two isolated subnets (`10.0.21.0/24`, `10.0.22.0/24`) with **no internet or NAT route** host **RDS PostgreSQL 16** (`db.t3.micro`, 20 GiB `gp3`, encrypted, `publicly_accessible = false`). Port `5432` is allowed **only** from the App Security Group.

---

## Project Structure

```text
aws-three-tier-webapp/
├── .github/
│   └── workflows/
│       └── deploy.yml              # Build, push to ECR, Terraform apply/destroy
├── app/
│   ├── .dockerignore
│   ├── Dockerfile                  # Lightweight python:3.12-slim + non-root user + Gunicorn
│   ├── app.py                      # Flask UI, /health, /ready, and /items CRUD API
│   └── requirements.txt            # Minimal pinned dependencies
├── terraform/
│   ├── provider.tf                 # AWS provider + commented S3 remote backend
│   ├── variables.tf                # Parameterized config (Free-Tier defaults)
│   ├── vpc.tf                      # VPC, 6 subnets (2 AZs), IGW, 1x NAT GW, route tables
│   ├── security_groups.tf          # Chained least-privilege SGs (ALB -> App -> DB)
│   ├── compute.tf                  # IAM role, ALB, TG, Launch Template, ASG
│   ├── database.tf                 # Private RDS PostgreSQL 16 + DB subnet group
│   ├── outputs.tf                  # ALB URL, health URL, RDS endpoint, VPC & ASG IDs
│   └── terraform.tfvars.example    # Safe template for local overrides
├── .gitignore
└── README.md
```

---

## Application Endpoints

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/` | Web dashboard showing app title, EC2 instance ID, DB status, and item manager |
| `GET` | `/health` | ALB liveness check (returns HTTP `200` JSON) |
| `GET` | `/ready` | Strict readiness check (returns `200` if DB reachable, `503` otherwise) |
| `GET` | `/items` | List all records from PostgreSQL |
| `GET` | `/items/<id>` | Fetch a single item by ID |
| `POST` | `/items` | Create a record (`{"name": "...", "description": "..."}`) |
| `PUT` | `/items/<id>` | Update an existing record |
| `DELETE` | `/items/<id>` | Delete a record by ID |

---

## Prerequisites

- An **AWS account** with permissions to manage VPC, EC2, ALB, ASG, IAM, RDS, and ECR.
- **AWS CLI v2** installed and configured (`aws configure`).
- **Docker** (with Docker Desktop running if on Windows/macOS).
- **Terraform >= 1.6.0** (1.10+ recommended if using S3 native `use_lockfile = true`).
- **Git** and a **GitHub** repository (for CI/CD).

---

## Step-by-Step Deployment (Local CLI)

### 1. Set Environment Variables

**macOS / Linux (Bash):**
```bash
export AWS_REGION="us-east-1"
export ECR_REPO="three-tier-app"
export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
export IMAGE_URI="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/${ECR_REPO}:latest"
```

**Windows (PowerShell):**
```powershell
$AWS_REGION = "us-east-1"
$ECR_REPO = "three-tier-app"
$AWS_ACCOUNT_ID = aws sts get-caller-identity --query Account --output text
$IMAGE_URI = "$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/$ECR_REPO`:latest"
```

### 2. Create the ECR Repository & Push the Docker Image

**Bash:**
```bash
aws ecr create-repository --repository-name "$ECR_REPO" --region "$AWS_REGION"

aws ecr get-login-password --region "$AWS_REGION" | \
  docker login --username AWS --password-stdin "${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

docker build --platform linux/amd64 -t "$IMAGE_URI" ./app
docker push "$IMAGE_URI"
```

**PowerShell:**
```powershell
aws ecr create-repository --repository-name $ECR_REPO --region $AWS_REGION

aws ecr get-login-password --region $AWS_REGION |
  docker login --username AWS --password-stdin "$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com"

docker build --platform linux/amd64 -t $IMAGE_URI ./app
docker push $IMAGE_URI
```

### 3. Configure Terraform Variables

Copy the example file and update `container_image_uri` and `db_password` (never commit `terraform.tfvars`):

```bash
cp terraform/terraform.tfvars.example terraform/terraform.tfvars
```

Edit `terraform/terraform.tfvars` with your real `IMAGE_URI` and a strong `db_password` (8+ characters; avoid `/`, `@`, quotes, and spaces).

### 4. Deploy Infrastructure with Terraform

```bash
cd terraform
terraform init
terraform fmt -check
terraform validate
terraform plan
terraform apply
```

Deployment takes roughly **6–10 minutes** (most of it is RDS provisioning and EC2 bootstrap).

### 5. Verify the Live Application

```bash
# Grab the ALB URL
ALB_URL=$(terraform output -raw alb_url)
echo "$ALB_URL"

# 1. Check ALB health endpoint
curl -s "${ALB_URL}/health"

# 2. Check database readiness
curl -s "${ALB_URL}/ready"

# 3. Create an item (POST) and verify persistence (GET)
curl -s -X POST "${ALB_URL}/items" \
  -H "Content-Type: application/json" \
  -d '{"name":"First Cloud Item","description":"Stored in private RDS PostgreSQL"}'

curl -s "${ALB_URL}/items"

# 4. Observe load balancing across EC2 instances (instance_id alternates)
for i in 1 2 3 4 5 6; do curl -s "${ALB_URL}/health"; echo ""; done
```

Open `$ALB_URL` in your browser and refresh a few times to see the EC2 instance ID switch while your items remain persisted in RDS!

---

## CI/CD with GitHub Actions

The workflow at [.github/workflows/deploy.yml](.github/workflows/deploy.yml) runs automatically on push to `main` and supports manual `workflow_dispatch` runs with either **`apply`** or **`destroy`**.

### Required GitHub Repository Secrets

Go to **GitHub Repo → Settings → Secrets and variables → Actions → New repository secret**:

| Secret Name | Value |
| :--- | :--- |
| `AWS_ACCESS_KEY_ID` | IAM access key ID for deployment user |
| `AWS_SECRET_ACCESS_KEY` | IAM secret access key for deployment user |
| `AWS_REGION` | AWS region (e.g., `us-east-1`) |
| `DB_USERNAME` | PostgreSQL master username (e.g., `appadmin`) |
| `DB_PASSWORD` | Strong PostgreSQL password (8+ chars; no `/`, `@`, quotes, or spaces) |

*(Optional)* Add a repository **Variable** named `ECR_REPOSITORY` if you want a custom repository name (defaults to `three-tier-app`).

### Important: Enable Remote Terraform State for CI/CD

GitHub Actions runners are ephemeral. Before relying on GitHub Actions for updates or `workflow_dispatch` → `destroy`, create a versioned S3 bucket and uncomment the `backend "s3"` block in `terraform/provider.tf`:

```bash
aws s3api create-bucket --bucket YOUR_UNIQUE_TF_STATE_BUCKET_NAME --region us-east-1
aws s3api put-bucket-versioning \
  --bucket YOUR_UNIQUE_TF_STATE_BUCKET_NAME \
  --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption \
  --bucket YOUR_UNIQUE_TF_STATE_BUCKET_NAME \
  --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
```

Then uncomment the `backend "s3"` block in `terraform/provider.tf`, update the bucket name, commit, and push.

---

## Cost Awareness & Free-Tier Notes

- **Free-Tier Eligible:** `t3.micro` EC2 (750 hrs/month), `db.t3.micro` RDS PostgreSQL with 20 GiB storage (750 hrs/month), ALB (750 hrs/month for new AWS accounts in their first 12 months).
- **⚠️ NOT Free-Tier Eligible:** The **NAT Gateway** costs roughly **\$0.045/hour (~ \$32/month)** plus data processing fees. This project intentionally uses **1 NAT Gateway instead of 2** to cut costs in half for coursework demos.
- **Production Hardening Notes:** For real production workloads, use 1 NAT Gateway per AZ, enable RDS `multi_az = true` and `deletion_protection = true`, add an ACM TLS certificate with an HTTPS `:443` listener on the ALB, use GitHub Actions OIDC instead of static IAM keys, and retrieve `DB_PASSWORD` from AWS Secrets Manager instead of EC2 `user_data`.

---

## Destroy Resources to Avoid Billing

**Always clean up after your demo or grading session!**

### Option A: Destroy via Terraform CLI
```bash
cd terraform
terraform destroy
```

### Option B: Destroy via GitHub Actions
Go to **Actions → Deploy Three-Tier Web App on AWS → Run workflow → Select `destroy` → Run workflow**. *(Requires remote S3 backend enabled.)*

### Clean Up ECR Images (Optional)
```bash
aws ecr delete-repository --repository-name three-tier-app --region us-east-1 --force
```

### Quick Billing Safety Checklist (AWS Console)
Verify none of the following remain after `terraform destroy`:
- [ ] NAT Gateways (**VPC → NAT gateways**)
- [ ] Elastic IPs (**VPC → Elastic IPs**)
- [ ] RDS instances (**RDS → Databases**)
- [ ] Load Balancers (**EC2 → Load Balancers**)
- [ ] Running EC2 instances (**EC2 → Instances**)
