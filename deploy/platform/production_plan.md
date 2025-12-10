# Production Deployment Plan

## Overview

This document outlines the path from the current educational platform implementation to a production-ready, scalable deployment using Terraform for infrastructure provisioning and Ansible for configuration management.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                                   CloudFront CDN                                        │
│  ┌─────────────────────────────────────────────────────────────────────────────────┐    │
│  │                    React Dashboard (S3 Static Hosting)                          │    │
│  │                         dashboard.crawl4ai.com                                  │    │
│  └─────────────────────────────────────────────────────────────────────────────────┘    │
└───────────────────────────────────────────┬─────────────────────────────────────────────┘
                                            │ API calls
                                            ▼
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                                          VPC                                            │
│  ┌─────────────────────────────────────────────────────────────────────────────────┐    │
│  │                              Public Subnet                                      │    │
│  │  ┌─────────────────────────────────────────────────────────────────────────┐    │    │
│  │  │                    Application Load Balancer                            │    │    │
│  │  │                      api.crawl4ai.com (ALB)                             │    │    │
│  │  └────────────────────────────────┬────────────────────────────────────────┘    │    │
│  └───────────────────────────────────┼─────────────────────────────────────────────┘    │
│                                      │                                                  │
│  ┌───────────────────────────────────┼─────────────────────────────────────────────┐    │
│  │                            Private Subnet                                       │    │
│  │                                   │                                             │    │
│  │                                   ▼                                             │    │
│  │                     ┌───────────────────────────┐                               │    │
│  │                     │    FastAPI Server (EC2)   │                               │    │
│  │                     │    • Auth & Credits       │                               │    │
│  │                     │    • Request validation   │                               │    │
│  │                     │    • Job orchestration    │                               │    │
│  │                     └─────────────┬─────────────┘                               │    │
│  │                                   │                                             │    │
│  │              ┌────────────────────┼────────────────────┐                        │    │
│  │              │ invoke             │                    │                        │    │
│  │              ▼                    ▼                    ▼                        │    │
│  │    ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐                │    │
│  │    │  Lambda Worker  │  │  Lambda Worker  │  │  Lambda Worker  │  ... (auto)    │    │
│  │    │  (Crawl Job)    │  │  (Crawl Job)    │  │  (Crawl Job)    │                │    │
│  │    │  2GB / 15min    │  │  2GB / 15min    │  │  2GB / 15min    │                │    │
│  │    └─────────────────┘  └─────────────────┘  └─────────────────┘                │    │
│  │                                   │                                             │    │
│  │                                   ▼                                             │    │
│  │                        ┌─────────────────┐                                      │    │
│  │                        │   PostgreSQL    │                                      │    │
│  │                        │   (RDS)         │                                      │    │
│  │                        └─────────────────┘                                      │    │
│  └─────────────────────────────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────────────────────────────┘
```

### Component Responsibilities

| Component | Responsibility | Scaling |
|-----------|---------------|---------|
| **FastAPI (EC2)** | Auth, credits, routing, response formatting | Vertical (upgrade instance) |
| **Lambda Workers** | Browser-based crawling, content extraction | Automatic (0 to 1000 concurrent) |
| **PostgreSQL (RDS)** | Credits, usage logs, user data | Vertical + read replicas |
| **React Dashboard** | User interface | CloudFront edge caching |

## Component Scaling Strategy

| Component | Scaling Method | Trigger | Min | Max |
|-----------|---------------|---------|-----|-----|
| React Dashboard | CloudFront CDN | Automatic (edge caching) | - | - |
| FastAPI (EC2) | Vertical | CPU > 70% | 1 | 1 (upgrade instance) |
| Lambda Workers | Automatic | Concurrent invocations | 0 | 1000 |
| Load Balancer | Managed (automatic) | Request rate | - | - |
| PostgreSQL | Vertical + Read Replicas | Connections, CPU | 1 primary | 3 replicas |

---

## Phase 1: Infrastructure (Terraform)

### Directory Structure

```
terraform/
├── environments/
│   ├── dev/
│   │   ├── main.tf
│   │   ├── variables.tf
│   │   └── terraform.tfvars
│   ├── staging/
│   └── production/
├── modules/
│   ├── vpc/
│   │   ├── main.tf
│   │   ├── variables.tf
│   │   └── outputs.tf
│   ├── alb/
│   ├── ec2-api/           # FastAPI server (single instance)
│   ├── lambda-worker/     # Crawl job workers
│   ├── ecr/               # Container registry for Lambda
│   ├── rds/
│   └── security/
└── global/
    └── iam/
```

### 1.1 VPC Module

```hcl
# terraform/modules/vpc/main.tf

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true

  tags = {
    Name        = "${var.environment}-c4ai-vpc"
    Environment = var.environment
  }
}

resource "aws_subnet" "public" {
  count                   = length(var.availability_zones)
  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 4, count.index)
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = true

  tags = {
    Name = "${var.environment}-public-${count.index + 1}"
    Type = "public"
  }
}

resource "aws_subnet" "private" {
  count             = length(var.availability_zones)
  vpc_id            = aws_vpc.main.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 4, count.index + length(var.availability_zones))
  availability_zone = var.availability_zones[count.index]

  tags = {
    Name = "${var.environment}-private-${count.index + 1}"
    Type = "private"
  }
}

resource "aws_nat_gateway" "main" {
  count         = length(var.availability_zones)
  allocation_id = aws_eip.nat[count.index].id
  subnet_id     = aws_subnet.public[count.index].id

  tags = {
    Name = "${var.environment}-nat-${count.index + 1}"
  }
}
```

### 1.2 EC2 API Server Module

```hcl
# terraform/modules/ec2-api/main.tf

resource "aws_instance" "api" {
  ami           = var.ami_id
  instance_type = var.instance_type  # t3.small for launch

  subnet_id              = var.private_subnet_id
  vpc_security_group_ids = [var.security_group_id]

  iam_instance_profile = var.instance_profile_name

  user_data = base64encode(templatefile("${path.module}/userdata.sh", {
    environment        = var.environment
    db_host            = var.db_host
    lambda_worker_arn  = var.lambda_worker_arn
  }))

  root_block_device {
    volume_size = 20
    volume_type = "gp3"
    encrypted   = true
  }

  tags = {
    Name        = "${var.environment}-c4ai-api"
    Environment = var.environment
    Component   = "api"
  }
}
```

### 1.3 Lambda Worker Module

```hcl
# terraform/modules/lambda-worker/main.tf

# ECR Repository for Lambda container image
resource "aws_ecr_repository" "crawler" {
  name                 = "${var.environment}-c4ai-crawler"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

# Lambda function for crawl jobs
resource "aws_lambda_function" "crawler" {
  function_name = "${var.environment}-c4ai-crawler"
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.crawler.repository_url}:${var.image_tag}"
  role          = aws_iam_role.lambda_exec.arn

  memory_size = 2048  # 2GB for browser operations
  timeout     = 900   # 15 minutes max

  vpc_config {
    subnet_ids         = var.private_subnet_ids
    security_group_ids = [var.lambda_sg_id]
  }

  environment {
    variables = {
      PLAYWRIGHT_BROWSERS_PATH = "/tmp/browsers"
      LOG_LEVEL                = "INFO"
    }
  }

  tags = {
    Name        = "${var.environment}-c4ai-crawler"
    Environment = var.environment
  }
}

# IAM role for Lambda
resource "aws_iam_role" "lambda_exec" {
  name = "${var.environment}-c4ai-lambda-exec"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "lambda.amazonaws.com"
      }
    }]
  })
}

# Lambda VPC access policy
resource "aws_iam_role_policy_attachment" "lambda_vpc" {
  role       = aws_iam_role.lambda_exec.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

# Allow EC2 to invoke Lambda
resource "aws_iam_role_policy" "ec2_invoke_lambda" {
  name = "${var.environment}-ec2-invoke-lambda"
  role = var.ec2_role_name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = aws_lambda_function.crawler.arn
    }]
  })
}

# CloudWatch log group
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${aws_lambda_function.crawler.function_name}"
  retention_in_days = 14
}
```

### 1.4 RDS Module (PostgreSQL)

```hcl
# terraform/modules/rds/main.tf

resource "aws_db_subnet_group" "main" {
  name       = "${var.environment}-c4ai-db-subnet"
  subnet_ids = var.private_subnet_ids

  tags = {
    Name        = "${var.environment}-c4ai-db-subnet"
    Environment = var.environment
  }
}

resource "aws_db_instance" "primary" {
  identifier     = "${var.environment}-c4ai-postgres"
  engine         = "postgres"
  engine_version = "15.4"

  instance_class        = var.instance_class
  allocated_storage     = var.allocated_storage
  max_allocated_storage = var.max_allocated_storage
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name  = "c4ai_platform"
  username = var.db_username
  password = var.db_password

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [var.db_security_group_id]

  multi_az               = var.environment == "production"
  backup_retention_period = var.environment == "production" ? 30 : 7
  backup_window          = "03:00-04:00"
  maintenance_window     = "Mon:04:00-Mon:05:00"

  performance_insights_enabled = true
  monitoring_interval          = 60
  monitoring_role_arn          = var.monitoring_role_arn

  deletion_protection = var.environment == "production"
  skip_final_snapshot = var.environment != "production"

  tags = {
    Name        = "${var.environment}-c4ai-postgres"
    Environment = var.environment
  }
}

resource "aws_db_instance" "replica" {
  count = var.environment == "production" ? var.replica_count : 0

  identifier          = "${var.environment}-c4ai-postgres-replica-${count.index + 1}"
  replicate_source_db = aws_db_instance.primary.identifier
  instance_class      = var.replica_instance_class

  storage_encrypted = true
  storage_type      = "gp3"

  vpc_security_group_ids = [var.db_security_group_id]

  performance_insights_enabled = true
  monitoring_interval          = 60
  monitoring_role_arn          = var.monitoring_role_arn

  tags = {
    Name        = "${var.environment}-c4ai-postgres-replica-${count.index + 1}"
    Environment = var.environment
    Role        = "replica"
  }
}
```

### 1.5 Application Load Balancer Module

```hcl
# terraform/modules/alb/main.tf

resource "aws_lb" "main" {
  name               = "${var.environment}-c4ai-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [var.alb_security_group_id]
  subnets            = var.public_subnet_ids

  enable_deletion_protection = var.environment == "production"

  tags = {
    Name        = "${var.environment}-c4ai-alb"
    Environment = var.environment
  }
}

resource "aws_lb_target_group" "c4ai" {
  name     = "${var.environment}-c4ai-tg"
  port     = 11235
  protocol = "HTTP"
  vpc_id   = var.vpc_id

  health_check {
    enabled             = true
    healthy_threshold   = 2
    unhealthy_threshold = 3
    timeout             = 5
    interval            = 30
    path                = "/health"
    matcher             = "200"
  }

  stickiness {
    type            = "lb_cookie"
    cookie_duration = 86400
    enabled         = false
  }
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.main.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.c4ai.arn
  }
}

resource "aws_lb_listener" "http_redirect" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}
```

### 1.6 Environment Configuration

```hcl
# terraform/environments/production/main.tf

terraform {
  required_version = ">= 1.5.0"

  backend "s3" {
    bucket         = "c4ai-terraform-state"
    key            = "production/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "c4ai-terraform-locks"
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "crawl4ai"
      Environment = "production"
      ManagedBy   = "terraform"
    }
  }
}

module "vpc" {
  source = "../../modules/vpc"

  environment        = "production"
  vpc_cidr           = "10.0.0.0/16"
  availability_zones = ["us-east-1a", "us-east-1b", "us-east-1c"]
}

module "rds" {
  source = "../../modules/rds"

  environment           = "production"
  private_subnet_ids    = module.vpc.private_subnet_ids
  db_security_group_id  = module.security.db_security_group_id
  monitoring_role_arn   = module.iam.rds_monitoring_role_arn

  instance_class        = "db.r6g.xlarge"
  allocated_storage     = 100
  max_allocated_storage = 500
  replica_count         = 2
  replica_instance_class = "db.r6g.large"

  db_username = var.db_username
  db_password = var.db_password
}

module "alb" {
  source = "../../modules/alb"

  environment           = "production"
  vpc_id                = module.vpc.vpc_id
  public_subnet_ids     = module.vpc.public_subnet_ids
  alb_security_group_id = module.security.alb_security_group_id
  certificate_arn       = var.certificate_arn
}

module "asg" {
  source = "../../modules/asg"

  environment        = "production"
  ami_id             = var.c4ai_ami_id
  instance_type      = "c6i.2xlarge"
  private_subnet_ids = module.vpc.private_subnet_ids
  security_group_id  = module.security.c4ai_security_group_id
  target_group_arn   = module.alb.target_group_arn
  instance_profile_name = module.iam.c4ai_instance_profile_name

  min_size         = 3
  max_size         = 20
  desired_capacity = 5

  db_host        = module.rds.primary_endpoint
  node_id_prefix = "prod"
}
```

---

## Phase 2: Configuration Management (Ansible)

### Directory Structure

```
ansible/
├── ansible.cfg
├── inventory/
│   ├── dev/
│   │   └── hosts.yml
│   ├── staging/
│   └── production/
│       ├── hosts.yml
│       └── group_vars/
│           ├── all.yml
│           └── vault.yml
├── playbooks/
│   ├── site.yml
│   ├── c4ai-nodes.yml
│   ├── database.yml
│   └── monitoring.yml
├── roles/
│   ├── common/
│   ├── docker/
│   ├── c4ai/
│   ├── postgres-client/
│   └── monitoring/
└── templates/
```

### 2.1 Main Playbook

```yaml
# ansible/playbooks/site.yml

---
- name: Configure all C4AI nodes
  hosts: c4ai_nodes
  become: true
  gather_facts: true

  pre_tasks:
    - name: Update apt cache
      apt:
        update_cache: true
        cache_valid_time: 3600

  roles:
    - common
    - docker
    - c4ai
    - monitoring

  post_tasks:
    - name: Verify C4AI is running
      uri:
        url: "http://localhost:11235/health"
        status_code: 200
      retries: 5
      delay: 10
```

### 2.2 C4AI Role

```yaml
# ansible/roles/c4ai/tasks/main.yml

---
- name: Create C4AI directories
  file:
    path: "{{ item }}"
    state: directory
    owner: "{{ c4ai_user }}"
    group: "{{ c4ai_group }}"
    mode: '0755'
  loop:
    - /opt/c4ai
    - /opt/c4ai/config
    - /var/log/c4ai

- name: Deploy C4AI configuration
  template:
    src: config.yml.j2
    dest: /opt/c4ai/config/config.yml
    owner: "{{ c4ai_user }}"
    group: "{{ c4ai_group }}"
    mode: '0600'
  notify: Restart C4AI

- name: Deploy docker-compose file
  template:
    src: docker-compose.yml.j2
    dest: /opt/c4ai/docker-compose.yml
    owner: "{{ c4ai_user }}"
    group: "{{ c4ai_group }}"
    mode: '0644'
  notify: Restart C4AI

- name: Pull C4AI Docker image
  docker_image:
    name: "{{ c4ai_image }}"
    tag: "{{ c4ai_version }}"
    source: pull
    force_source: "{{ c4ai_force_pull | default(false) }}"

- name: Start C4AI container
  docker_compose:
    project_src: /opt/c4ai
    state: present
    pull: false
  register: c4ai_start

- name: Wait for C4AI to be healthy
  uri:
    url: "http://localhost:11235/health"
    status_code: 200
  retries: 12
  delay: 5
  when: c4ai_start.changed
```

### 2.3 C4AI Docker Compose Template

```yaml
# ansible/roles/c4ai/templates/docker-compose.yml.j2

version: "3.8"

services:
  c4ai:
    image: {{ c4ai_image }}:{{ c4ai_version }}
    container_name: c4ai
    restart: unless-stopped
    ports:
      - "11235:11235"
    environment:
      - C4AI_NODE_ID={{ ansible_hostname }}
      - C4AI_PLATFORM_ENABLED=true
      - DATABASE_URL=postgresql://{{ db_user }}:{{ db_password }}@{{ db_host }}:5432/{{ db_name }}
      - REDIS_URL=redis://{{ redis_host }}:6379/0
      - LOG_LEVEL={{ log_level | default('INFO') }}
    volumes:
      - /dev/shm:/dev/shm
      - /var/log/c4ai:/app/logs
    deploy:
      resources:
        limits:
          memory: {{ c4ai_memory_limit | default('4G') }}
        reservations:
          memory: {{ c4ai_memory_reservation | default('2G') }}
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:11235/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 60s
    logging:
      driver: json-file
      options:
        max-size: "100m"
        max-file: "5"
```

### 2.4 Inventory Configuration

```yaml
# ansible/inventory/production/hosts.yml

all:
  children:
    c4ai_nodes:
      hosts:
        # Populated dynamically by AWS dynamic inventory
      vars:
        ansible_user: ubuntu
        ansible_ssh_private_key_file: ~/.ssh/c4ai-production.pem

    databases:
      hosts:
        # RDS endpoints (for client configuration only)
      vars:
        db_host: "{{ lookup('aws_ssm', '/c4ai/production/db_host') }}"
```

### 2.5 Variables and Secrets

```yaml
# ansible/inventory/production/group_vars/all.yml

---
environment: production
c4ai_image: unclecode/crawl4ai
c4ai_version: "{{ lookup('aws_ssm', '/c4ai/production/version') }}"

c4ai_user: c4ai
c4ai_group: c4ai

c4ai_memory_limit: "8G"
c4ai_memory_reservation: "4G"

db_host: "{{ lookup('aws_ssm', '/c4ai/production/db_host') }}"
db_name: c4ai_platform
db_user: "{{ lookup('aws_ssm', '/c4ai/production/db_user') }}"

redis_host: "{{ lookup('aws_ssm', '/c4ai/production/redis_host') }}"

log_level: INFO
```

```yaml
# ansible/inventory/production/group_vars/vault.yml (encrypted)

---
db_password: "{{ lookup('aws_ssm', '/c4ai/production/db_password', decrypt=true) }}"
```

---

## Phase 3: Database Schema (PostgreSQL)

### 3.1 Migration Files

```sql
-- migrations/001_initial_schema.sql

-- Users and authentication
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username VARCHAR(255) UNIQUE NOT NULL,
    token VARCHAR(255) UNIQUE NOT NULL,
    credits_remaining INTEGER NOT NULL DEFAULT 0,
    credits_lifetime INTEGER NOT NULL DEFAULT 0,
    tier VARCHAR(50) NOT NULL DEFAULT 'free',
    rate_limit_rpm INTEGER NOT NULL DEFAULT 60,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_request_at TIMESTAMPTZ,
    is_active BOOLEAN NOT NULL DEFAULT true
);

CREATE INDEX idx_users_token ON users(token);
CREATE INDEX idx_users_username ON users(username);
CREATE INDEX idx_users_tier ON users(tier);

-- API Keys (multiple per user)
CREATE TABLE api_keys (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key_hash VARCHAR(255) NOT NULL,
    key_prefix VARCHAR(8) NOT NULL,  -- First 8 chars for identification
    name VARCHAR(255) NOT NULL,
    scopes TEXT[] DEFAULT '{}',
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at TIMESTAMPTZ,
    is_active BOOLEAN NOT NULL DEFAULT true
);

CREATE INDEX idx_api_keys_user_id ON api_keys(user_id);
CREATE INDEX idx_api_keys_key_hash ON api_keys(key_hash);
CREATE INDEX idx_api_keys_prefix ON api_keys(key_prefix);

-- Credit transactions (audit log)
CREATE TABLE credit_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    amount INTEGER NOT NULL,  -- Positive = add, Negative = deduct
    balance_after INTEGER NOT NULL,
    transaction_type VARCHAR(50) NOT NULL,  -- 'request', 'purchase', 'grant', 'refund'
    reference_id VARCHAR(255),  -- Request ID, payment ID, etc.
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_credit_transactions_user_id ON credit_transactions(user_id);
CREATE INDEX idx_credit_transactions_created_at ON credit_transactions(created_at);
CREATE INDEX idx_credit_transactions_type ON credit_transactions(transaction_type);

-- Usage logs (time-series optimized)
CREATE TABLE usage_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id),
    api_key_id UUID REFERENCES api_keys(id),
    request_id VARCHAR(255) NOT NULL,
    endpoint VARCHAR(255) NOT NULL,
    method VARCHAR(10) NOT NULL,
    status_code INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    node_id VARCHAR(50) NOT NULL,
    credits_used INTEGER NOT NULL DEFAULT 1,
    request_size_bytes INTEGER,
    response_size_bytes INTEGER,
    url_crawled TEXT,
    error_message TEXT,
    client_ip INET,
    user_agent TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Partition by month for efficient querying and cleanup
CREATE INDEX idx_usage_logs_user_id ON usage_logs(user_id);
CREATE INDEX idx_usage_logs_created_at ON usage_logs(created_at);
CREATE INDEX idx_usage_logs_endpoint ON usage_logs(endpoint);
CREATE INDEX idx_usage_logs_node_id ON usage_logs(node_id);

-- Enable pg_partman for automatic partition management (optional)
-- SELECT partman.create_parent('public.usage_logs', 'created_at', 'native', 'monthly');

-- Pricing tiers
CREATE TABLE pricing_tiers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(50) UNIQUE NOT NULL,
    credits_per_month INTEGER NOT NULL,
    price_cents INTEGER NOT NULL,
    rate_limit_rpm INTEGER NOT NULL,
    features JSONB DEFAULT '{}',
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO pricing_tiers (name, credits_per_month, price_cents, rate_limit_rpm, features) VALUES
    ('free', 100, 0, 10, '{"support": "community"}'),
    ('starter', 10000, 2900, 60, '{"support": "email"}'),
    ('professional', 100000, 9900, 300, '{"support": "priority", "sla": "99.9%"}'),
    ('enterprise', -1, -1, 1000, '{"support": "dedicated", "sla": "99.99%", "custom": true}');

-- Updated at trigger
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at();
```

### 3.2 Database Access Layer

```python
# platform/database/models.py

from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean, DateTime, Integer, String, Text, ForeignKey, Index
)
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID as PGUUID, ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class TransactionType(str, Enum):
    REQUEST = "request"
    PURCHASE = "purchase"
    GRANT = "grant"
    REFUND = "refund"


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True, default=uuid4)
    username: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    token: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    credits_remaining: Mapped[int] = mapped_column(Integer, default=0)
    credits_lifetime: Mapped[int] = mapped_column(Integer, default=0)
    tier: Mapped[str] = mapped_column(String(50), default="free")
    rate_limit_rpm: Mapped[int] = mapped_column(Integer, default=60)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    last_request_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    api_keys: Mapped[list["APIKey"]] = relationship(back_populates="user")
    transactions: Mapped[list["CreditTransaction"]] = relationship(back_populates="user")


class APIKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    user: Mapped["User"] = relationship(back_populates="api_keys")


class CreditTransaction(Base):
    __tablename__ = "credit_transactions"

    id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(50), nullable=False)
    reference_id: Mapped[Optional[str]] = mapped_column(String(255))
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="transactions")


class UsageLog(Base):
    __tablename__ = "usage_logs"

    id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    api_key_id: Mapped[Optional[UUID]] = mapped_column(ForeignKey("api_keys.id"))
    request_id: Mapped[str] = mapped_column(String(255), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(255), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(String(50), nullable=False)
    credits_used: Mapped[int] = mapped_column(Integer, default=1)
    request_size_bytes: Mapped[Optional[int]] = mapped_column(Integer)
    response_size_bytes: Mapped[Optional[int]] = mapped_column(Integer)
    url_crawled: Mapped[Optional[str]] = mapped_column(Text)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    client_ip: Mapped[Optional[str]] = mapped_column(INET)
    user_agent: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
```

### 3.3 Credit Service

```python
# platform/services/credit_service.py

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from ..database.models import User, CreditTransaction, TransactionType


class CreditService:
    """Production-ready credit management with PostgreSQL."""

    def __init__(self, database_url: str):
        self.engine = create_async_engine(
            database_url,
            pool_size=20,
            max_overflow=10,
            pool_timeout=30,
            pool_recycle=1800,
        )
        self.session_factory = async_sessionmaker(
            self.engine,
            expire_on_commit=False,
        )

    @asynccontextmanager
    async def session(self):
        async with self.session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def get_user_by_token(self, token: str) -> Optional[User]:
        """Look up user by token."""
        async with self.session() as session:
            result = await session.execute(
                select(User).where(User.token == token, User.is_active == True)
            )
            return result.scalar_one_or_none()

    async def deduct_credits(
        self,
        user_id: UUID,
        amount: int = 1,
        reference_id: Optional[str] = None,
        description: Optional[str] = None,
    ) -> int:
        """Atomically deduct credits and log transaction.

        Uses SELECT FOR UPDATE to prevent race conditions.
        """
        async with self.session() as session:
            # Lock the user row for update
            result = await session.execute(
                select(User)
                .where(User.id == user_id)
                .with_for_update()
            )
            user = result.scalar_one_or_none()

            if not user:
                raise ValueError(f"User {user_id} not found")

            if user.credits_remaining < amount:
                raise ValueError("Insufficient credits")

            # Deduct credits
            new_balance = user.credits_remaining - amount
            user.credits_remaining = new_balance
            user.last_request_at = datetime.utcnow()

            # Log transaction
            transaction = CreditTransaction(
                user_id=user_id,
                amount=-amount,
                balance_after=new_balance,
                transaction_type=TransactionType.REQUEST,
                reference_id=reference_id,
                description=description,
            )
            session.add(transaction)

            return new_balance

    async def add_credits(
        self,
        user_id: UUID,
        amount: int,
        transaction_type: TransactionType,
        reference_id: Optional[str] = None,
        description: Optional[str] = None,
    ) -> int:
        """Add credits to user account."""
        async with self.session() as session:
            result = await session.execute(
                select(User)
                .where(User.id == user_id)
                .with_for_update()
            )
            user = result.scalar_one_or_none()

            if not user:
                raise ValueError(f"User {user_id} not found")

            new_balance = user.credits_remaining + amount
            user.credits_remaining = new_balance
            user.credits_lifetime += amount

            transaction = CreditTransaction(
                user_id=user_id,
                amount=amount,
                balance_after=new_balance,
                transaction_type=transaction_type,
                reference_id=reference_id,
                description=description,
            )
            session.add(transaction)

            return new_balance

    async def get_balance(self, user_id: UUID) -> int:
        """Get current credit balance."""
        async with self.session() as session:
            result = await session.execute(
                select(User.credits_remaining).where(User.id == user_id)
            )
            balance = result.scalar_one_or_none()
            return balance if balance is not None else 0
```

---

## Phase 4: Deployment Pipeline

### 4.1 GitHub Actions Workflow

```yaml
# .github/workflows/deploy.yml

name: Deploy C4AI Platform

on:
  push:
    branches: [main]
    paths:
      - 'deploy/**'
      - 'terraform/**'
      - 'ansible/**'
  workflow_dispatch:
    inputs:
      environment:
        description: 'Target environment'
        required: true
        type: choice
        options:
          - staging
          - production

env:
  AWS_REGION: us-east-1

jobs:
  terraform-plan:
    runs-on: ubuntu-latest
    environment: ${{ github.event.inputs.environment || 'staging' }}
    steps:
      - uses: actions/checkout@v4

      - name: Configure AWS credentials
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ${{ env.AWS_REGION }}

      - name: Setup Terraform
        uses: hashicorp/setup-terraform@v3
        with:
          terraform_version: 1.5.7

      - name: Terraform Init
        working-directory: terraform/environments/${{ github.event.inputs.environment || 'staging' }}
        run: terraform init

      - name: Terraform Plan
        working-directory: terraform/environments/${{ github.event.inputs.environment || 'staging' }}
        run: terraform plan -out=tfplan

      - name: Upload Plan
        uses: actions/upload-artifact@v4
        with:
          name: tfplan
          path: terraform/environments/${{ github.event.inputs.environment || 'staging' }}/tfplan

  terraform-apply:
    needs: terraform-plan
    runs-on: ubuntu-latest
    environment: ${{ github.event.inputs.environment || 'staging' }}
    if: github.ref == 'refs/heads/main'
    steps:
      - uses: actions/checkout@v4

      - name: Configure AWS credentials
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ${{ env.AWS_REGION }}

      - name: Download Plan
        uses: actions/download-artifact@v4
        with:
          name: tfplan
          path: terraform/environments/${{ github.event.inputs.environment || 'staging' }}

      - name: Setup Terraform
        uses: hashicorp/setup-terraform@v3

      - name: Terraform Apply
        working-directory: terraform/environments/${{ github.event.inputs.environment || 'staging' }}
        run: terraform apply -auto-approve tfplan

  ansible-deploy:
    needs: terraform-apply
    runs-on: ubuntu-latest
    environment: ${{ github.event.inputs.environment || 'staging' }}
    steps:
      - uses: actions/checkout@v4

      - name: Configure AWS credentials
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ${{ env.AWS_REGION }}

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Install Ansible
        run: |
          pip install ansible boto3 botocore

      - name: Run Ansible Playbook
        working-directory: ansible
        env:
          ANSIBLE_HOST_KEY_CHECKING: 'false'
        run: |
          ansible-playbook playbooks/site.yml \
            -i inventory/${{ github.event.inputs.environment || 'staging' }} \
            --private-key <(echo "${{ secrets.SSH_PRIVATE_KEY }}")
```

---

## Phase 5: Monitoring and Observability

### 5.1 CloudWatch Metrics

```hcl
# terraform/modules/monitoring/main.tf

resource "aws_cloudwatch_dashboard" "c4ai" {
  dashboard_name = "${var.environment}-c4ai-dashboard"

  dashboard_body = jsonencode({
    widgets = [
      {
        type   = "metric"
        x      = 0
        y      = 0
        width  = 12
        height = 6
        properties = {
          title  = "Request Rate"
          region = var.aws_region
          metrics = [
            ["AWS/ApplicationELB", "RequestCount", "LoadBalancer", var.alb_arn_suffix]
          ]
          stat   = "Sum"
          period = 60
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 0
        width  = 12
        height = 6
        properties = {
          title  = "Response Time"
          region = var.aws_region
          metrics = [
            ["AWS/ApplicationELB", "TargetResponseTime", "LoadBalancer", var.alb_arn_suffix]
          ]
          stat   = "Average"
          period = 60
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 6
        width  = 12
        height = 6
        properties = {
          title  = "ASG Instance Count"
          region = var.aws_region
          metrics = [
            ["AWS/AutoScaling", "GroupInServiceInstances", "AutoScalingGroupName", var.asg_name]
          ]
          stat   = "Average"
          period = 60
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 6
        width  = 12
        height = 6
        properties = {
          title  = "Database Connections"
          region = var.aws_region
          metrics = [
            ["AWS/RDS", "DatabaseConnections", "DBInstanceIdentifier", var.db_instance_id]
          ]
          stat   = "Average"
          period = 60
        }
      }
    ]
  })
}

resource "aws_cloudwatch_metric_alarm" "high_cpu" {
  alarm_name          = "${var.environment}-c4ai-high-cpu"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "CPUUtilization"
  namespace           = "AWS/EC2"
  period              = 300
  statistic           = "Average"
  threshold           = 80
  alarm_description   = "C4AI nodes CPU utilization is high"

  dimensions = {
    AutoScalingGroupName = var.asg_name
  }

  alarm_actions = [var.sns_topic_arn]
  ok_actions    = [var.sns_topic_arn]
}
```

---

## Phase 6: React Dashboard Frontend

### 6.1 Dashboard Features

| Feature | Description |
|---------|-------------|
| **Credit Overview** | Current balance, usage trends, low-credit alerts |
| **Usage Analytics** | Request history, endpoint breakdown, response times |
| **API Key Management** | Create, revoke, rotate keys with scopes |
| **Billing & Invoices** | Purchase credits, view transaction history |
| **Account Settings** | Profile, notifications, security settings |

### 6.2 Project Structure

```
dashboard/
├── public/
│   ├── index.html
│   └── favicon.ico
├── src/
│   ├── components/
│   │   ├── common/
│   │   │   ├── Button.tsx
│   │   │   ├── Card.tsx
│   │   │   ├── Modal.tsx
│   │   │   └── LoadingSpinner.tsx
│   │   ├── layout/
│   │   │   ├── Sidebar.tsx
│   │   │   ├── Header.tsx
│   │   │   └── Layout.tsx
│   │   ├── credits/
│   │   │   ├── CreditBalance.tsx
│   │   │   ├── CreditHistory.tsx
│   │   │   └── PurchaseCredits.tsx
│   │   ├── usage/
│   │   │   ├── UsageChart.tsx
│   │   │   ├── UsageTable.tsx
│   │   │   └── EndpointBreakdown.tsx
│   │   └── api-keys/
│   │       ├── ApiKeyList.tsx
│   │       ├── CreateApiKey.tsx
│   │       └── ApiKeyScopes.tsx
│   ├── pages/
│   │   ├── Dashboard.tsx
│   │   ├── Usage.tsx
│   │   ├── ApiKeys.tsx
│   │   ├── Billing.tsx
│   │   ├── Settings.tsx
│   │   └── Login.tsx
│   ├── hooks/
│   │   ├── useCredits.ts
│   │   ├── useUsage.ts
│   │   ├── useApiKeys.ts
│   │   └── useAuth.ts
│   ├── services/
│   │   ├── api.ts
│   │   ├── auth.ts
│   │   └── analytics.ts
│   ├── store/
│   │   ├── index.ts
│   │   ├── authSlice.ts
│   │   └── creditsSlice.ts
│   ├── types/
│   │   └── index.ts
│   ├── utils/
│   │   ├── formatters.ts
│   │   └── validators.ts
│   ├── App.tsx
│   └── main.tsx
├── package.json
├── tsconfig.json
├── vite.config.ts
└── tailwind.config.js
```

### 6.3 Technology Stack

| Category | Technology | Rationale |
|----------|------------|-----------|
| Framework | React 18 + TypeScript | Type safety, ecosystem maturity |
| Build Tool | Vite | Fast HMR, optimized production builds |
| Styling | Tailwind CSS | Utility-first, consistent design |
| State | Zustand | Lightweight, no boilerplate |
| Data Fetching | TanStack Query | Caching, background updates, optimistic UI |
| Charts | Recharts | React-native, responsive charts |
| Forms | React Hook Form + Zod | Performant forms with schema validation |
| Routing | React Router v6 | Standard, well-supported |
| Auth | Auth0 / Clerk | Managed auth with social login |

### 6.4 Key Components

```tsx
// src/components/credits/CreditBalance.tsx

import { useCredits } from '@/hooks/useCredits';
import { Card } from '@/components/common/Card';
import { formatNumber } from '@/utils/formatters';

export function CreditBalance() {
  const { balance, isLoading, lowCreditThreshold } = useCredits();
  const isLow = balance < lowCreditThreshold;

  if (isLoading) return <Card.Skeleton />;

  return (
    <Card>
      <Card.Header>
        <Card.Title>Credit Balance</Card.Title>
      </Card.Header>
      <Card.Content>
        <div className="flex items-baseline gap-2">
          <span className={`text-4xl font-bold ${isLow ? 'text-red-500' : 'text-green-600'}`}>
            {formatNumber(balance)}
          </span>
          <span className="text-gray-500">credits remaining</span>
        </div>
        {isLow && (
          <p className="mt-2 text-sm text-red-500">
            Low balance! Consider purchasing more credits.
          </p>
        )}
      </Card.Content>
      <Card.Footer>
        <Button href="/billing">Purchase Credits</Button>
      </Card.Footer>
    </Card>
  );
}
```

```tsx
// src/components/usage/UsageChart.tsx

import { useUsage } from '@/hooks/useUsage';
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts';

interface UsageChartProps {
  period: '7d' | '30d' | '90d';
}

export function UsageChart({ period }: UsageChartProps) {
  const { data, isLoading } = useUsage({ period });

  if (isLoading) return <ChartSkeleton />;

  return (
    <div className="h-64">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data}>
          <defs>
            <linearGradient id="colorRequests" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.3} />
              <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
            </linearGradient>
          </defs>
          <XAxis dataKey="date" tickFormatter={formatDate} />
          <YAxis />
          <Tooltip content={<CustomTooltip />} />
          <Area
            type="monotone"
            dataKey="requests"
            stroke="#3b82f6"
            fill="url(#colorRequests)"
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
```

```tsx
// src/hooks/useCredits.ts

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/services/api';

export function useCredits() {
  const queryClient = useQueryClient();

  const { data, isLoading, error } = useQuery({
    queryKey: ['credits'],
    queryFn: () => api.get('/account/credits'),
    refetchInterval: 30000, // Refresh every 30s
  });

  const purchaseMutation = useMutation({
    mutationFn: (amount: number) => api.post('/account/credits/purchase', { amount }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['credits'] });
    },
  });

  return {
    balance: data?.credits_remaining ?? 0,
    tier: data?.tier ?? 'free',
    lowCreditThreshold: 100,
    isLoading,
    error,
    purchase: purchaseMutation.mutate,
    isPurchasing: purchaseMutation.isPending,
  };
}
```

### 6.5 API Integration

```typescript
// src/services/api.ts

import axios from 'axios';

const API_BASE_URL = import.meta.env.VITE_API_URL || 'https://api.crawl4ai.com';

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor - add auth token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('api_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Response interceptor - handle errors
api.interceptors.response.use(
  (response) => response.data,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('api_token');
      window.location.href = '/login';
    }
    if (error.response?.status === 402) {
      // Redirect to billing on insufficient credits
      window.location.href = '/billing?reason=insufficient_credits';
    }
    return Promise.reject(error);
  }
);
```

### 6.6 Production Infrastructure (Terraform)

```hcl
# terraform/modules/frontend/main.tf

# S3 bucket for static hosting
resource "aws_s3_bucket" "dashboard" {
  bucket = "${var.environment}-c4ai-dashboard"

  tags = {
    Name        = "${var.environment}-c4ai-dashboard"
    Environment = var.environment
  }
}

resource "aws_s3_bucket_website_configuration" "dashboard" {
  bucket = aws_s3_bucket.dashboard.id

  index_document {
    suffix = "index.html"
  }

  error_document {
    key = "index.html"  # SPA fallback
  }
}

resource "aws_s3_bucket_public_access_block" "dashboard" {
  bucket = aws_s3_bucket.dashboard.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# CloudFront Origin Access Identity
resource "aws_cloudfront_origin_access_identity" "dashboard" {
  comment = "OAI for ${var.environment} dashboard"
}

# S3 bucket policy for CloudFront
resource "aws_s3_bucket_policy" "dashboard" {
  bucket = aws_s3_bucket.dashboard.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowCloudFrontAccess"
        Effect    = "Allow"
        Principal = {
          AWS = aws_cloudfront_origin_access_identity.dashboard.iam_arn
        }
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.dashboard.arn}/*"
      }
    ]
  })
}

# CloudFront distribution
resource "aws_cloudfront_distribution" "dashboard" {
  enabled             = true
  is_ipv6_enabled     = true
  default_root_object = "index.html"
  aliases             = [var.dashboard_domain]
  price_class         = "PriceClass_100"

  origin {
    domain_name = aws_s3_bucket.dashboard.bucket_regional_domain_name
    origin_id   = "S3-Dashboard"

    s3_origin_config {
      origin_access_identity = aws_cloudfront_origin_access_identity.dashboard.cloudfront_access_identity_path
    }
  }

  default_cache_behavior {
    allowed_methods  = ["GET", "HEAD", "OPTIONS"]
    cached_methods   = ["GET", "HEAD"]
    target_origin_id = "S3-Dashboard"

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    viewer_protocol_policy = "redirect-to-https"
    min_ttl                = 0
    default_ttl            = 3600
    max_ttl                = 86400
    compress               = true
  }

  # SPA routing - serve index.html for all paths
  custom_error_response {
    error_code         = 403
    response_code      = 200
    response_page_path = "/index.html"
  }

  custom_error_response {
    error_code         = 404
    response_code      = 200
    response_page_path = "/index.html"
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    acm_certificate_arn      = var.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }

  tags = {
    Name        = "${var.environment}-c4ai-dashboard"
    Environment = var.environment
  }
}

# Route53 record
resource "aws_route53_record" "dashboard" {
  zone_id = var.route53_zone_id
  name    = var.dashboard_domain
  type    = "A"

  alias {
    name                   = aws_cloudfront_distribution.dashboard.domain_name
    zone_id                = aws_cloudfront_distribution.dashboard.hosted_zone_id
    evaluate_target_health = false
  }
}
```

### 6.7 Frontend CI/CD Pipeline

```yaml
# .github/workflows/deploy-dashboard.yml

name: Deploy Dashboard

on:
  push:
    branches: [main]
    paths:
      - 'dashboard/**'
  workflow_dispatch:
    inputs:
      environment:
        description: 'Target environment'
        required: true
        type: choice
        options:
          - staging
          - production

env:
  NODE_VERSION: '20'

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Setup Node.js
        uses: actions/setup-node@v4
        with:
          node-version: ${{ env.NODE_VERSION }}
          cache: 'npm'
          cache-dependency-path: dashboard/package-lock.json

      - name: Install dependencies
        working-directory: dashboard
        run: npm ci

      - name: Run linter
        working-directory: dashboard
        run: npm run lint

      - name: Run type check
        working-directory: dashboard
        run: npm run type-check

      - name: Run tests
        working-directory: dashboard
        run: npm run test -- --coverage

      - name: Upload coverage
        uses: codecov/codecov-action@v4
        with:
          files: dashboard/coverage/lcov.info
          flags: frontend

  build:
    needs: test
    runs-on: ubuntu-latest
    environment: ${{ github.event.inputs.environment || 'staging' }}
    steps:
      - uses: actions/checkout@v4

      - name: Setup Node.js
        uses: actions/setup-node@v4
        with:
          node-version: ${{ env.NODE_VERSION }}
          cache: 'npm'
          cache-dependency-path: dashboard/package-lock.json

      - name: Install dependencies
        working-directory: dashboard
        run: npm ci

      - name: Build
        working-directory: dashboard
        env:
          VITE_API_URL: ${{ vars.API_URL }}
          VITE_AUTH0_DOMAIN: ${{ vars.AUTH0_DOMAIN }}
          VITE_AUTH0_CLIENT_ID: ${{ vars.AUTH0_CLIENT_ID }}
        run: npm run build

      - name: Upload build artifacts
        uses: actions/upload-artifact@v4
        with:
          name: dashboard-build
          path: dashboard/dist
          retention-days: 7

  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment: ${{ github.event.inputs.environment || 'staging' }}
    steps:
      - name: Download build artifacts
        uses: actions/download-artifact@v4
        with:
          name: dashboard-build
          path: dist

      - name: Configure AWS credentials
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: us-east-1

      - name: Deploy to S3
        run: |
          aws s3 sync dist/ s3://${{ vars.S3_BUCKET }}/ \
            --delete \
            --cache-control "public, max-age=31536000, immutable" \
            --exclude "index.html" \
            --exclude "*.json"

          # Deploy index.html and manifest with no-cache
          aws s3 cp dist/index.html s3://${{ vars.S3_BUCKET }}/index.html \
            --cache-control "no-cache, no-store, must-revalidate"

      - name: Invalidate CloudFront cache
        run: |
          aws cloudfront create-invalidation \
            --distribution-id ${{ vars.CLOUDFRONT_DISTRIBUTION_ID }} \
            --paths "/*"

      - name: Notify deployment
        if: success()
        run: |
          echo "Dashboard deployed to https://${{ vars.DASHBOARD_DOMAIN }}"
```

### 6.8 Environment Configuration

```typescript
// dashboard/src/config/env.ts

interface EnvConfig {
  apiUrl: string;
  auth0Domain: string;
  auth0ClientId: string;
  environment: 'development' | 'staging' | 'production';
}

export const config: EnvConfig = {
  apiUrl: import.meta.env.VITE_API_URL || 'http://localhost:8080',
  auth0Domain: import.meta.env.VITE_AUTH0_DOMAIN || '',
  auth0ClientId: import.meta.env.VITE_AUTH0_CLIENT_ID || '',
  environment: import.meta.env.MODE as EnvConfig['environment'],
};

// Validate required env vars in production
if (config.environment === 'production') {
  const required = ['apiUrl', 'auth0Domain', 'auth0ClientId'] as const;
  for (const key of required) {
    if (!config[key]) {
      throw new Error(`Missing required environment variable: VITE_${key.toUpperCase()}`);
    }
  }
}
```

---

## Rollout Plan

### Week 1-2: Foundation
- [ ] Set up Terraform state backend (S3 + DynamoDB)
- [ ] Create VPC and networking modules
- [ ] Set up RDS PostgreSQL
- [ ] Run database migrations
- [ ] Configure AWS SSM Parameter Store for secrets

### Week 3-4: Compute Layer
- [ ] Create AMI with Docker and dependencies
- [ ] Configure Auto Scaling Group
- [ ] Set up Application Load Balancer
- [ ] Configure health checks and target groups
- [ ] Test scaling policies

### Week 5-6: Configuration Management
- [ ] Set up Ansible inventory with AWS dynamic inventory
- [ ] Create and test playbooks
- [ ] Configure secrets management
- [ ] Test end-to-end deployment

### Week 7-8: Observability
- [ ] Set up CloudWatch dashboards
- [ ] Configure alerting (PagerDuty/Slack)
- [ ] Set up log aggregation
- [ ] Create runbooks for common issues

### Week 9-10: React Dashboard
- [ ] Initialize React project with Vite + TypeScript
- [ ] Implement authentication flow (Auth0/Clerk)
- [ ] Build credit balance and usage analytics pages
- [ ] Create API key management interface
- [ ] Set up S3 + CloudFront infrastructure
- [ ] Configure CI/CD pipeline for frontend

### Week 11-12: Integration & Testing
- [ ] End-to-end testing (Playwright)
- [ ] Performance optimization (bundle size, lazy loading)
- [ ] Accessibility audit (WCAG 2.1 AA)
- [ ] Cross-browser testing

### Week 13-14: Production Readiness
- [ ] Security audit (frontend + backend)
- [ ] Load testing
- [ ] Disaster recovery testing
- [ ] Documentation review
- [ ] Production deployment

---

## Cost Estimates (AWS)

### Launch Phase (Low Traffic: < 50K requests/month)

| Component | Spec | Monthly Cost (USD) |
|-----------|------|-------------------|
| EC2 (FastAPI) | t3.small | ~$15 |
| Lambda Workers | 50K req × 30s × 2GB | ~$50 |
| RDS | db.t4g.micro | ~$13 |
| ALB | Standard | ~$16 |
| NAT Gateway | 1x | ~$32 |
| CloudWatch | Standard | ~$10 |
| **Backend Subtotal** | | **~$136/month** |

### Frontend Infrastructure

| Component | Size/Usage | Monthly Cost (USD) |
|-----------|-----------|-------------------|
| S3 (Dashboard) | 1GB storage | ~$0.02 |
| CloudFront | 100GB transfer | ~$8.50 |
| Route53 | Hosted zone | ~$0.50 |
| ACM Certificate | Free | $0 |
| Auth0 (Free tier) | Up to 7,000 MAU | $0 |
| **Frontend Subtotal** | | **~$10/month** |

### Total Estimated Cost (Launch)

| Category | Monthly Cost (USD) |
|----------|-------------------|
| Backend Infrastructure | ~$136 |
| Frontend Infrastructure | ~$10 |
| **Total** | **~$146/month** |

### Growth Phase (Medium Traffic: 200K requests/month)

| Component | Spec | Monthly Cost (USD) |
|-----------|------|-------------------|
| EC2 (FastAPI) | t3.medium | ~$30 |
| Lambda Workers | 200K req × 30s × 2GB | ~$200 |
| RDS | db.t4g.small | ~$26 |
| ALB | Standard | ~$20 |
| NAT Gateway | 1x | ~$35 |
| CloudWatch | Standard | ~$15 |
| **Total** | | **~$340/month** |

### Cost Comparison: Lambda vs Always-On EC2

| Traffic Level | Lambda Workers | EC2 ASG (3 nodes) | Savings |
|---------------|---------------|-------------------|---------|
| 10K req/month | ~$10 | ~$750 | 98% |
| 50K req/month | ~$50 | ~$750 | 93% |
| 200K req/month | ~$200 | ~$750 | 73% |
| 500K req/month | ~$500 | ~$750 | 33% |

Note: Lambda becomes cost-equivalent to EC2 at ~600K requests/month. At that point, consider adding dedicated EC2 workers for high-volume crawling.

---

## Security Considerations

1. **Network Security**
   - Private subnets for all compute and database resources
   - Security groups with least-privilege rules
   - VPC flow logs enabled

2. **Secrets Management**
   - AWS SSM Parameter Store for secrets
   - IAM roles for EC2 instances (no static credentials)
   - Database credentials rotated via Secrets Manager

3. **API Security**
   - Token hashing (bcrypt) for API keys
   - Rate limiting per user tier
   - Request validation and sanitization

4. **Compliance**
   - Encryption at rest (EBS, RDS)
   - Encryption in transit (TLS 1.3)
   - Audit logging for all admin actions

---

## Appendix A: Lambda Worker Implementation

### Lambda Container Dockerfile

```dockerfile
# Dockerfile.lambda
FROM public.ecr.aws/lambda/python:3.11

# Install system dependencies for Chromium
RUN yum install -y \
    atk \
    cups-libs \
    gtk3 \
    libXcomposite \
    libXdamage \
    libXrandr \
    pango \
    alsa-lib \
    && yum clean all

# Install Python dependencies
COPY requirements-lambda.txt .
RUN pip install --no-cache-dir -r requirements-lambda.txt

# Install Playwright with Chromium only
RUN playwright install chromium --with-deps

# Copy worker code
COPY lambda_worker.py ${LAMBDA_TASK_ROOT}/

CMD ["lambda_worker.handler"]
```

### Lambda Worker Code

```python
# lambda_worker.py

import json
import asyncio
from crawl4ai import AsyncWebCrawler

async def crawl(url: str, options: dict) -> dict:
    """Execute crawl and return results."""
    async with AsyncWebCrawler(verbose=False) as crawler:
        result = await crawler.arun(
            url=url,
            wait_for=options.get("wait_for"),
            bypass_cache=True
        )

        return {
            "success": result.success,
            "markdown": result.markdown,
            "html": result.html if options.get("include_html") else None,
            "links": result.links if options.get("include_links") else None,
        }

def handler(event, context):
    """Lambda entry point."""
    url = event.get("url")
    options = event.get("options", {})

    if not url:
        return {"error": "url required", "success": False}

    try:
        loop = asyncio.get_event_loop()
        result = loop.run_until_complete(crawl(url, options))
        return result
    except Exception as e:
        return {"error": str(e), "success": False}
```

### FastAPI Lambda Integration

```python
# In server.py - add Lambda invocation

import boto3
import json
import os
from functools import lru_cache

@lru_cache()
def get_lambda_client():
    return boto3.client('lambda', region_name=os.environ.get('AWS_REGION', 'us-east-1'))

async def invoke_crawl_lambda(url: str, options: dict) -> dict:
    """Invoke Lambda worker for crawl job."""
    client = get_lambda_client()

    payload = {"url": url, "options": options}

    response = client.invoke(
        FunctionName=os.environ.get("CRAWL_LAMBDA_ARN"),
        InvocationType="RequestResponse",
        Payload=json.dumps(payload)
    )

    result = json.loads(response["Payload"].read())

    if response.get("FunctionError"):
        raise Exception(f"Lambda error: {result.get('error', 'Unknown error')}")

    return result

# Update endpoint to use Lambda
@app.post("/md")
async def extract_markdown(request: CrawlRequest):
    # Auth and credits handled by middleware
    result = await invoke_crawl_lambda(
        url=request.url,
        options={"wait_for": request.wait_for}
    )

    if not result.get("success"):
        raise HTTPException(500, result.get("error", "Crawl failed"))

    return {"markdown": result["markdown"], "success": True}
```

### Build and Deploy Lambda

```bash
# Build and push Lambda container
aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin $ECR_REPO

docker build -f Dockerfile.lambda -t c4ai-crawler:latest .
docker tag c4ai-crawler:latest $ECR_REPO:latest
docker push $ECR_REPO:latest

# Update Lambda function
aws lambda update-function-code \
  --function-name production-c4ai-crawler \
  --image-uri $ECR_REPO:latest
```

### Scaling Triggers

| Metric | Threshold | Action |
|--------|-----------|--------|
| Lambda cold starts | > 30% | Add provisioned concurrency ($24/instance/month) |
| P95 latency | > 20s | Check browser init, consider warm pool |
| Lambda cost | > $500/month | Evaluate EC2 workers for high-volume |
| Timeout errors | > 5% | Increase timeout or chunk large jobs |
