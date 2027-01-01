# ============================================================================
# AETHER — Root Module Variables
# ============================================================================

variable "deployment_profile" {
  type        = string
  description = "Aether deployment profile driving cost/resource toggles (see config/deployment_profiles.yaml)."
  default     = "production"

  validation {
    condition = contains(
      ["staging", "production"],
      var.deployment_profile,
    )
    error_message = "deployment_profile must be staging or production."
  }
}

variable "deployment_lane" {
  type        = string
  description = "Additive staging overlay. full preserves the complete rehearsal; pilot keeps the canonical staging profile while deferring Kyber workforce/GCP gates."
  default     = "full"

  validation {
    condition = contains(["full", "pilot"], var.deployment_lane) && (
      var.deployment_lane != "pilot" || var.deployment_profile == "staging"
    )
    error_message = "deployment_lane must be full or pilot; pilot is valid only with deployment_profile=staging."
  }
}

variable "identity_verification_secrets_enabled" {
  type        = bool
  description = "Mount the identity verification active and previous keys only after both Secrets Manager secrets have AWSCURRENT versions."
  default     = false
}

# Backend releases are always pinned to an immutable digest. The optional ML
# digest is unused today because staging and production run ML inline and do
# not provision a dedicated ML image.
variable "backend_image_digest" {
  type        = string
  description = "Immutable backend image digest selected by the release manifest"
  validation {
    condition     = can(regex("^sha256:[0-9a-f]{64}$", var.backend_image_digest))
    error_message = "backend_image_digest must be an immutable sha256 digest."
  }
}

variable "ml_image_digest" {
  type        = string
  description = "Immutable ML serving digest; empty while both profiles run ML inline"
  default     = ""
  validation {
    condition     = var.ml_image_digest == "" || can(regex("^sha256:[0-9a-f]{64}$", var.ml_image_digest))
    error_message = "ml_image_digest must be empty or an immutable sha256 digest."
  }
}

variable "enable_access_mcp_repository" {
  type        = bool
  description = "Opt in to the dedicated aether-access-mcp ECR repository. Provision this first, then publish an immutable image before enabling the service."
  default     = false
  validation {
    condition = !var.enable_access_mcp_repository || (
      (var.deployment_profile == "production" && var.environment == "production") ||
      (var.deployment_profile == "staging" && var.environment == "staging")
    )
    error_message = "The aether-access-mcp ECR repository has one persistent owner per account: deployment_profile=production with environment=production, or deployment_profile=staging with environment=staging."
  }
}

variable "enable_access_mcp" {
  type        = bool
  description = "Opt in to the customer-facing Access Kit MCP ECS service and ALB route. Requires the dedicated image repository and an immutable image digest."
  default     = false
  validation {
    condition = !var.enable_access_mcp || (
      var.enable_access_mcp_repository &&
      (
        (var.deployment_profile == "production" && var.environment == "production") ||
        (var.deployment_profile == "staging" && var.environment == "staging")
      ) &&
      can(regex("^sha256:[0-9a-f]{64}$", var.access_mcp_image_digest))
    )
    error_message = "enable_access_mcp requires enable_access_mcp_repository=true, the production or staging state owner, and an immutable access_mcp_image_digest."
  }
}

variable "enable_access_mcp_oauth" {
  type        = bool
  description = "Opt in to the dedicated Auth0 delegated-read resource and MCP OAuth discovery. Requires reviewed Auth0 client onboarding."
  default     = false
  validation {
    condition     = !var.enable_access_mcp_oauth || (var.enable_access_mcp && var.auth0_domain != "")
    error_message = "enable_access_mcp_oauth requires the customer MCP service and an Auth0 domain."
  }
}

variable "enable_access_mcp_dcr" {
  type        = bool
  description = "Opt in to MCP client self-registration (Auth0 Dynamic Client Registration and Client ID Metadata Documents). Registered hosts are third-party clients whose only access is a read-only default grant on the MCP audience. Requires enable_access_mcp_oauth."
  default     = false
  validation {
    condition     = !var.enable_access_mcp_dcr || var.enable_access_mcp_oauth
    error_message = "enable_access_mcp_dcr requires enable_access_mcp_oauth."
  }
}

variable "enable_access_continuations" {
  type        = bool
  description = "Opt in to the existing tenant continuation authority on the API task for bounded Access Kit create/get calls. Defaults off."
  default     = false
}

variable "enable_agent_deployment_registry" {
  type        = bool
  description = "Run the agent deployment registry (signed agent events and attestation-key registration) on production-profile tasks. On by default, matching config/release/feature_flags/production.yaml; staging is driven by the release manifest."
  default     = true
}

variable "access_mcp_image_digest" {
  type        = string
  description = "Immutable sha256 digest of the image in the aether-access-mcp ECR repository; required only when enable_access_mcp is true."
  default     = ""
  validation {
    condition     = var.access_mcp_image_digest == "" || can(regex("^sha256:[0-9a-f]{64}$", var.access_mcp_image_digest))
    error_message = "access_mcp_image_digest must be empty or an immutable sha256 digest."
  }
}

variable "access_mcp_path" {
  type        = string
  description = "HTTP path routed from the API hostname to the Access Kit MCP service."
  default     = "/v1/access/mcp"
  validation {
    condition = (
      can(regex("^/[A-Za-z0-9/_-]{1,90}$", var.access_mcp_path)) &&
      !startswith(var.access_mcp_path, "//") &&
      !startswith(lower(var.access_mcp_path), "/mcp") &&
      !endswith(var.access_mcp_path, "/") &&
      !strcontains(var.access_mcp_path, "//")
    )
    error_message = "access_mcp_path must be a bounded absolute path of letters, numbers, underscores, slashes, or hyphens without a trailing or repeated slash, and must not overlap the reserved /mcp* tfmcp route."
  }
}

variable "access_mcp_desired_count" {
  type        = number
  description = "Fixed number of customer Access Kit MCP Fargate tasks. The deployment has no autoscaling and caps this at four tasks."
  default     = 2
  validation {
    condition     = var.access_mcp_desired_count >= 1 && var.access_mcp_desired_count <= 4 && floor(var.access_mcp_desired_count) == var.access_mcp_desired_count
    error_message = "access_mcp_desired_count must be an integer between 1 and 4."
  }
}

variable "access_mcp_allowed_origins" {
  type        = list(string)
  description = "Optional exact HTTPS origins permitted by the Access Kit MCP CORS/Origin guard. Empty allows server-to-server requests without Origin and rejects browser Origins."
  default     = []
  validation {
    condition = alltrue([
      for origin in var.access_mcp_allowed_origins :
      try(
        can(regex("^https://[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*(:[0-9]{1,5})?$", origin)) &&
        length(regex("^https://([^:/?#]+)", origin)[0]) <= 253 &&
        (
          can(regex("^https://[0-9.]+(:[0-9]+)?$", origin)) ? (
            length(split(".", regex("^https://([0-9.]+)", origin)[0])) == 4 &&
            alltrue([
              for octet in split(".", regex("^https://([0-9.]+)", origin)[0]) :
              try(
                can(regex("^(0|[1-9][0-9]{0,2})$", octet)) && tonumber(octet) <= 255,
                false,
              )
            ])
          ) : true
        ) &&
        (
          can(regex(":([0-9]+)$", origin)) ? (
            tonumber(regex(":([0-9]+)$", origin)[0]) >= 1 &&
            tonumber(regex(":([0-9]+)$", origin)[0]) <= 65535
          ) : true
        ),
        false,
      )
    ])
    error_message = "access_mcp_allowed_origins must contain exact HTTPS origins with valid DNS/IPv4 hosts and optional ports from 1 through 65535; credentials, paths, query strings, fragments, malformed hosts, and IPv6 literals are not accepted."
  }
}

variable "environment" {
  type        = string
  description = "Deployment environment (production or staging)"
  default     = "production"

  validation {
    condition = contains(
      ["production", "staging"],
      var.environment,
    )
    error_message = "environment must be one of: production, staging."
  }
}

# The staging wake/sleep switch. Deliberately a root variable rather than a
# tfvars constant: the whole point is that an operator or a schedule flips it
# between applies without editing reviewed configuration.
variable "staging_state" {
  type        = string
  description = <<-EOT
    Lifecycle state for a profile that declares one, resolved against
    `profiles.<profile>.staging_state.states` in
    config/runtime_deployment.yaml. `asleep` multiplies every declared
    desired_count and autoscaling bound by zero, so a sleeping environment owns
    exactly the same services and the same roles as an awake one and wakes by
    flipping this single input rather than by planning a differently-shaped
    topology. Profiles that declare no `staging_state` block (today: everything
    except staging) ignore it entirely — the multiplier falls back to 1.
  EOT
  default     = "awake"

  validation {
    # The two states config/runtime_deployment.yaml declares. Restricting them
    # here fails on a typo at plan time; without it `try(...)` in profiles.tf
    # would silently fall back to the multiplier 1 and an operator who typed
    # "sleep" would be told the environment is asleep while it kept running.
    condition     = contains(["awake", "asleep"], var.staging_state)
    error_message = "staging_state must be one of: awake, asleep."
  }
}

variable "staging_listener_target_group_arn" {
  type        = string
  description = "Optional maintenance target group ARN used during a reviewed staging backend target-group replacement transition"
  default     = ""
  validation {
    condition     = var.staging_listener_target_group_arn == "" || can(regex("^arn:aws:elasticloadbalancing:[^:]+:[0-9]{12}:targetgroup/", var.staging_listener_target_group_arn))
    error_message = "staging_listener_target_group_arn must be empty or an ELB target-group ARN."
  }
}

variable "aws_region" {
  type        = string
  description = "AWS region to deploy resources into"
  default     = "us-east-1"
}

variable "project" {
  type        = string
  description = "Project name used for resource naming and tagging"
  default     = "AETHER"
}

variable "ecr_repository_encryption_types" {
  type        = map(string)
  default     = {}
  description = "Optional per-repository ECR encryption overrides. Defaults to KMS for every repository."

  validation {
    condition = alltrue([
      for repository, encryption_type in var.ecr_repository_encryption_types :
      contains(["aether-backend", "aether-ml-serving", "aether-kyber", "aether-aether", "aether-access-mcp"], repository) &&
      contains(["KMS", "AES256"], encryption_type) &&
      (repository != "aether-access-mcp" || encryption_type == "KMS")
    ])
    error_message = "ECR overrides must target a reviewed repository; aether-access-mcp must use KMS encryption."
  }
}

variable "ecr_repository_tag_mutabilities" {
  type        = map(string)
  default     = {}
  description = "Optional per-repository ECR tag mutability overrides. Existing repositories default to MUTABLE; aether-access-mcp is immutable."

  validation {
    condition = alltrue([
      for repository, mutability in var.ecr_repository_tag_mutabilities :
      contains(["aether-backend", "aether-ml-serving", "aether-kyber", "aether-aether", "aether-access-mcp"], repository) &&
      contains(["MUTABLE", "IMMUTABLE"], mutability) &&
      (repository != "aether-access-mcp" || mutability == "IMMUTABLE")
    ])
    error_message = "ECR mutability overrides must target a reviewed repository; aether-access-mcp tags must remain immutable."
  }
}

# --------------------------------------------------------------------------
# Network
# --------------------------------------------------------------------------

variable "vpc_cidr" {
  type        = string
  description = "CIDR block for the VPC"
  default     = "10.0.0.0/16"
}

# Replaces the former enable_nat_gateway_ha bool, which could only choose
# between one NAT and three and had no way to express "no NAT at all" — the
# posture every cost-capped profile actually wants.
variable "network_egress_mode" {
  type        = string
  description = <<-EOT
    Outbound egress topology for ECS tasks. null = use the deployment profile
    default (staging and production: public_ip). Setting this to a NAT mode is
    the explicit opt-in that the
    `nat_gateway_unless_explicit` policy in config/deployment_profiles.yaml
    requires. vpc_endpoints and none both provision zero NAT Gateways.
  EOT
  default     = null

  validation {
    condition = var.network_egress_mode == null ? true : contains(
      ["public_ip", "single_nat", "ha_nat", "vpc_endpoints", "none"],
      var.network_egress_mode,
    )
    error_message = "network_egress_mode must be one of: public_ip, single_nat, ha_nat, vpc_endpoints, none."
  }

  # `vpc_endpoints` is a declared mode with no implementation: modules/vpc_endpoints
  # exists but the root never instantiates it, and this mode provisions no NAT and
  # assigns no public IP. Selecting it would therefore put tasks in private subnets
  # with no route to anywhere — ECR pulls fail with CannotPullContainerError, the
  # deployment circuit-breaker rolls back, and the service never reaches steady
  # state. That is precisely the defect this egress work was written to fix, so the
  # mode fails at plan time rather than silently degrading to `none`.
  #
  # To implement it: instantiate modules/vpc_endpoints for the interface endpoints
  # the runtime actually needs (ecr.api, ecr.dkr, s3 gateway, secretsmanager, logs,
  # sqs, sns, dynamodb gateway), price them in config/aws_price_book.yaml — interface
  # endpoints are ~$7.30/endpoint/month each, so this is NOT automatically cheaper
  # than a NAT Gateway and needs the comparison written down — then delete this block.
  validation {
    condition     = var.network_egress_mode != "vpc_endpoints"
    error_message = <<-EOT
      network_egress_mode = "vpc_endpoints" is declared but not implemented: the
      root never instantiates modules/vpc_endpoints, so this mode would leave ECS
      tasks in private subnets with no egress and no endpoints. Use public_ip
      (zero NAT cost) or single_nat/ha_nat. See variables.tf for what implementing
      it requires.
    EOT
  }
}

# --------------------------------------------------------------------------
# Aurora Serverless v2 (E3 — replaces RDS as the active database)
# --------------------------------------------------------------------------

variable "aurora_min_acu" {
  type        = number
  description = "Aurora Serverless v2 minimum capacity units. 0 = auto-pause (staging); 0.5 = always warm (prod)."
  default     = 0.5
}

variable "aurora_max_acu" {
  type        = number
  description = "Aurora Serverless v2 maximum capacity units."
  default     = 4
}

variable "aurora_backup_retention_days" {
  type        = number
  description = "Automated backup retention in days."
  default     = 7
}

variable "aurora_express_mode" {
  type        = bool
  description = "Use AWS-managed encryption for Aurora instead of a customer-managed KMS key. Required for AWS Free-tier accounts."
  default     = false
}

variable "skip_aurora" {
  type        = bool
  description = "Skip Aurora provisioning entirely. Use on AWS Free-tier accounts where Aurora requires WithExpressConfiguration (Internet Access Gateway, no VPC). Everything else in the stack is validated; Aurora is added back when the account is upgraded."
  default     = false
}

# --------------------------------------------------------------------------
# RDS Postgres (kept for rollback safety — decommission after E3 validation)
# --------------------------------------------------------------------------

variable "db_instance_class" {
  type        = string
  description = "RDS instance class"
  default     = "db.t3.medium"
}

variable "db_name" {
  type        = string
  description = "Initial database name"
  default     = "aether"
}

variable "db_multi_az" {
  type        = bool
  description = "Enable Multi-AZ for RDS (recommended true in production)"
  default     = true
}

variable "db_allocated_storage" {
  type        = number
  description = "Initial RDS allocated storage in GiB"
  default     = 100
}

variable "db_max_allocated_storage" {
  type        = number
  description = "Maximum storage for RDS autoscaling in GiB"
  default     = 500
}

# --------------------------------------------------------------------------
# ElastiCache Redis
# --------------------------------------------------------------------------

variable "redis_node_type" {
  type        = string
  description = "ElastiCache Redis node type"
  default     = "cache.t3.micro"
}

variable "redis_num_cache_nodes" {
  type        = number
  description = "Number of cache nodes in the Redis cluster"
  default     = 1
}

# --------------------------------------------------------------------------
# MSK Kafka
# --------------------------------------------------------------------------

variable "msk_broker_instance_type" {
  type        = string
  description = "MSK broker instance type"
  default     = "kafka.m5.large"
}

variable "msk_kafka_version" {
  type        = string
  description = "Apache Kafka version for MSK"
  default     = "3.5.1"
}

variable "msk_broker_count" {
  type        = number
  description = "Number of MSK broker nodes (must be a multiple of the number of AZs)"
  default     = 3
}

variable "msk_broker_volume_size" {
  type        = number
  description = "EBS volume size in GiB per MSK broker"
  default     = 100
}

# --------------------------------------------------------------------------
# ECS / Compute
# --------------------------------------------------------------------------

# The aether-backend (api) task's sizing, baseline and autoscaling envelope are
# NOT variables. They are read from the api service in
# config/runtime_deployment.yaml by profiles.tf (local.api_cpu, local.api_memory,
# local.api_desired_count, local.api_min_capacity, local.api_max_capacity) and
# passed to modules/ecs from there. The former ecs_backend_cpu /
# ecs_backend_memory / ecs_backend_min_capacity / ecs_backend_max_capacity
# variables were a second, silently divergent source of truth for the same four
# numbers: their defaults (1024/2048/1/10) disagreed with the matrix's
# old larger api sizing and no tfvars file set them, so an apply quietly ran a
# different capacity than the one reviewed. Only the ML serving
# task, which the matrix does not describe, is still sized by variable.

variable "ecs_ml_cpu" {
  type        = number
  description = "CPU units for the aether-ml-serving task"
  default     = 2048
}

variable "ecs_ml_memory" {
  type        = number
  description = "Memory in MiB for the aether-ml-serving task"
  default     = 4096
}

variable "ecs_ml_min_capacity" {
  type        = number
  description = "Minimum number of aether-ml-serving tasks"
  default     = 1
}

variable "ecs_ml_max_capacity" {
  type        = number
  description = "Maximum number of aether-ml-serving tasks for auto-scaling"
  default     = 10
}

# --------------------------------------------------------------------------
# ALB / HTTPS
# --------------------------------------------------------------------------

variable "acm_certificate_arn" {
  type        = string
  description = "ARN of the ACM certificate for the HTTPS listener (must be in the same region)"
}

variable "domain_name" {
  type        = string
  description = "Primary domain name for the API (e.g. api.olympuslabsml.com)"
}

# --------------------------------------------------------------------------
# Provider-credential CMK (modules/kms_credentials)
# --------------------------------------------------------------------------

variable "enable_credential_kms" {
  type        = bool
  default     = true
  description = <<-EOT
    Whether the provider-credential envelope-encryption CMK
    (modules/kms_credentials) is created. Defaults to true — every non-local
    deployment stores real provider credentials, so the cipher is
    CREDENTIAL_CIPHER=aws_kms and needs this key (flat $1/month, required as
    `credential_kms` by every profile's cost policy). The key carries
    lifecycle.prevent_destroy because it is the root of trust for stored
    provider credentials. terraform test apply-runs tear their created
    resources down afterwards and cannot destroy a prevent_destroy resource,
    so the throwaway apply run (tests/profile_plan.tftest.hcl
    staging_awake_applied) passes false and leaves CMK coverage to the six plan
    runs that assert length(module.kms_credentials) == 1. Production defaults
    stay true.
  EOT
}

variable "kms_key_admin_role_arns" {
  type        = list(string)
  description = "Role ARNs that must retain explicit lockout-safe administrative control of the provider-credential CMK."
  default     = []
}

# --------------------------------------------------------------------------
# Neptune
# --------------------------------------------------------------------------

variable "neptune_instance_class" {
  type        = string
  description = "Neptune DB instance class"
  default     = "db.r6g.large"
}

variable "neptune_cluster_size" {
  type        = number
  description = "Number of Neptune cluster instances (1 writer + N-1 readers)"
  default     = 1
}

# --------------------------------------------------------------------------
# Monitoring
# --------------------------------------------------------------------------

variable "alert_email" {
  type        = string
  description = "Email address to receive CloudWatch alarm notifications"
}

variable "log_retention_days" {
  type        = number
  description = "CloudWatch log retention period in days (INFO/DEBUG ship to S3 via Vector; keep only WARN+ in CW)"
  default     = 3
}

# --------------------------------------------------------------------------
# Auth0
# --------------------------------------------------------------------------

# The Auth0 management client id and secret are NOT declared here, on purpose.
# A root variable is reproduced in full in `terraform show -json` output
# regardless of `sensitive = true`, so declaring either secret here would put it
# in clear text in every plan artifact. The public tenant domain is safe to pass
# as `auth0_domain` for the hosted SPA build; the Auth0 provider still takes
# AUTH0_DOMAIN / AUTH0_CLIENT_ID / AUTH0_CLIENT_SECRET from its own environment.
# See modules/auth0/main.tf.
#
# Do not "restore for convenience": there is no way to declare a root variable
# that a plan JSON will not contain.

variable "auth0_api_audience" {
  type        = string
  description = "Audience identifier for the AETHER API resource server"
  default     = "https://api.aether.io"
}

variable "auth0_domain" {
  type        = string
  description = "Auth0 tenant domain injected into hosted SPA builds (the provider itself reads AUTH0_DOMAIN from the runner environment)."
}

variable "aether_app_url" {
  type        = string
  description = "Public URL of the Aether customer app (e.g. https://app.olympuslabsml.com)"

  validation {
    # Auth0 callback/logout URLs and the SPA's redirect URIs append paths to it.
    condition     = !endswith(var.aether_app_url, "/")
    error_message = "aether_app_url must not end with a slash."
  }
}

variable "kyber_app_url" {
  type        = string
  description = "Public URL of the Kyber operator console (e.g. https://kyber.olympuslabsml.com)"
}

variable "platform_operator_emails" {
  type        = list(string)
  description = "Founders and internal staff who join the platform operator tenant as owner on a verified sign-in (pilot staging only). Reviewed here so their access survives a database reset."
  default     = ["osaze@olympuslabsml.com", "team@olympuslabsml.com"]

  validation {
    condition     = alltrue([for e in var.platform_operator_emails : can(regex("^[^@\\s,]+@[a-z0-9.-]+\\.[a-z]{2,}$", lower(trimspace(e))))])
    error_message = "platform_operator_emails must be plain email addresses (no commas or spaces)."
  }
}

variable "platform_operator_tenant_ids" {
  type        = list(string)
  description = "Tenant ids that run the platform (PLATFORM_OPERATOR_TENANT_IDS). Admin and diagnostics routes admit only these tenants, the staging first-admin bootstrap tenant, or a Kyber operator; a customer owner's admin role is not enough. Set per lane; empty admits no configured operator tenant."
  default     = []

  validation {
    condition     = alltrue([for t in var.platform_operator_tenant_ids : can(regex("^[A-Za-z0-9_.:-]+$", trimspace(t)))])
    error_message = "platform_operator_tenant_ids must be plain tenant ids (no commas or spaces)."
  }
}

variable "kyber_google_hosted_domain" {
  type        = string
  description = "Google Workspace domain accepted by the Kyber workforce OIDC flow"
  default     = "olympuslabsml.com"

  validation {
    condition     = can(regex("^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\\.[a-z]{2,}$", lower(trimspace(var.kyber_google_hosted_domain))))
    error_message = "kyber_google_hosted_domain must be a concrete DNS domain such as olympuslabsml.com."
  }
}

variable "kyber_bootstrap_founder_email" {
  type        = string
  description = "Google Workspace email of the Kyber founder. Its first Google sign-in into an empty workforce creates the founder principal (once; a durable marker closes the path). Empty disables founder-on-first-sign-in."
  default     = ""
}

# Auth0 social sign-in credentials for tenants and end users (Google, Apple).
# Supplied from CI secrets; a provider is enabled only when its credentials
# are present, in every lane.
variable "auth0_google_client_id" {
  type      = string
  default   = ""
  sensitive = true
}

variable "auth0_google_client_secret" {
  type      = string
  default   = ""
  sensitive = true
}

variable "auth0_apple_client_id" {
  type      = string
  default   = ""
  sensitive = true
}

variable "auth0_apple_client_secret" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Sign in with Apple private key (.p8 content)"
}

variable "auth0_apple_team_id" {
  type    = string
  default = ""
}

variable "auth0_apple_key_id" {
  type    = string
  default = ""
}

variable "api_cors_origins" {
  type        = list(string)
  description = "Optional explicit API CORS origin list. When empty, Terraform derives the canonical Aether, Kyber, and public Amplify origins."
  default     = []
}

variable "enable_frontend_previews" {
  type        = bool
  description = "Host per-PR previews of the Aether app (branch pr-<N> of an unconnected Amplify app, deployed and torn down by .github/workflows/frontend-preview.yml). Staging only: previews call the staging API, which allows exactly https://pr-<N>.<preview domain> via CORS_PREVIEW_ORIGIN_SUFFIX."
  default     = false
}

variable "enable_social_connections" {
  type        = bool
  description = "Enable optional social identity-provider connections. Keep false until provider credentials and Auth0 management scopes are approved."
  default     = true
}

# --------------------------------------------------------------------------
# Amplify Hosting
# --------------------------------------------------------------------------

variable "amplify_github_access_token" {
  type        = string
  sensitive   = true
  description = "GitHub repository access token required by AWS Amplify for every GitHub-backed app, including public repositories. Must have the minimum repository-read access required by the repository."
  default     = ""
}

variable "amplify_github_repository" {
  type        = string
  description = "GitHub repository URL for Amplify apps (e.g. https://github.com/DammnThatsCrazy/AETHER)."
  default     = "https://github.com/DammnThatsCrazy/AETHER"
}

variable "amplify_branch" {
  type        = string
  description = "Git branch Amplify builds from. Empty selects the environment's promotion branch: staging builds from the persistent `staging` branch; any other profile builds from `main`."
  default     = ""
}

variable "amplify_custom_domain_enabled" {
  type        = bool
  description = "Associate Amplify applications with the profile's canonical public domain. Squarespace remains authoritative when Route 53 hosting is disabled."
  default     = false
}

variable "amplify_domain_name" {
  type        = string
  description = "Root domain for Amplify custom domains and Route 53 zone (e.g. olympuslabsml.com)."
  default     = "olympuslabsml.com"
}

variable "status_api_url" {
  type        = string
  description = "Public HTTPS health endpoint consumed by the status application after the profile's API hostname, certificate, and CORS path are verified."
  default     = ""
}

# --------------------------------------------------------------------------
# Squarespace & DNS
# --------------------------------------------------------------------------

variable "squarespace_hosted_zone_enabled" {
  type        = bool
  description = "Opt in to a Route 53 hosted zone and Squarespace-shaped DNS records. Keep false while Squarespace remains authoritative; add Amplify association targets there instead."
  default     = false
}

variable "product_dns_zone_id" {
  type        = string
  description = "Route 53 hosted zone ID for amplify_domain_name, delegated from the registrar and created outside this root. When set, this root manages the product records (Amplify subdomains, api, certificate validation) in it. Leave empty while the registrar holds the records."
  default     = ""

  validation {
    condition     = var.product_dns_zone_id == "" || can(regex("^Z[A-Z0-9]{8,32}$", var.product_dns_zone_id))
    error_message = "product_dns_zone_id must be empty or a Route 53 hosted zone ID such as Z0123456789ABC."
  }
}

variable "product_dns_validation_cnames" {
  type        = map(string)
  description = "Certificate validation CNAMEs to keep in the product DNS zone, as {name relative to amplify_domain_name = target}. Public values from Amplify domain associations and ACM."
  default     = {}
}

variable "squarespace_verification_code" {
  type        = string
  description = "Squarespace domain verification CNAME record name (e.g. a1b2c3d4e5f6). Leave empty to skip the verification record."
  default     = ""
}


variable "kyber_cname_target" {
  type        = string
  description = "Optional internal CNAME target for the Kyber operator console. It is ignored unless kyber_internal_dns_enabled is true."
  default     = ""
}

variable "kyber_internal_dns_enabled" {
  type        = bool
  description = "Explicitly enable the reviewed internal Kyber DNS record. Keep false so end users receive no public Kyber surface."
  default     = false
}

variable "status_cname_target" {
  type        = string
  description = "Legacy external status CNAME target. The managed Amplify status app takes precedence when static frontends are enabled."
  default     = ""
}

variable "email_enabled" {
  type        = bool
  description = "Send transactional email (lead notifications, account mail) through SES from email_sender_domain. The SES domain identity must be verified; while the account is in the SES sandbox only verified recipients receive mail."
  default     = false
}

variable "email_sender_domain" {
  type        = string
  description = "Verified SES domain identity the backend sends from."
  default     = "olympuslabsml.com"

  validation {
    condition     = can(regex("^[a-z0-9-]+(\\.[a-z0-9-]+)+$", var.email_sender_domain))
    error_message = "email_sender_domain must be a bare domain name."
  }
}

variable "lead_notification_email" {
  type        = string
  description = "Inbox that receives contact and pilot-request notifications."
  default     = "team@olympuslabsml.com"

  validation {
    condition     = can(regex("^[^@\\s,]+@[a-z0-9.-]+\\.[a-z]{2,}$", lower(var.lead_notification_email)))
    error_message = "lead_notification_email must be a plain email address."
  }
}

variable "feature_secrets_enabled" {
  type        = list(string)
  description = "Optional feature key secrets the backend tasks mount: work-evidence-signing-key, serpapi-api-key, dataforseo-login, dataforseo-password, dune-api-key. List one only after aether/<name> holds a value and is imported into state."
  default     = []

  validation {
    condition = alltrue([
      for name in var.feature_secrets_enabled : contains([
        "work-evidence-signing-key",
        "serpapi-api-key",
        "dataforseo-login",
        "dataforseo-password",
        "dune-api-key",
      ], name)
    ]) && length(distinct(var.feature_secrets_enabled)) == length(var.feature_secrets_enabled)
    error_message = "feature_secrets_enabled may list each of work-evidence-signing-key, serpapi-api-key, dataforseo-login, dataforseo-password and dune-api-key at most once."
  }
}

variable "stripe_annual_prices_enabled" {
  type        = bool
  description = "Offer yearly billing for Beta, Gamma and Delta: tasks mount aether/stripe-price-{beta,gamma,delta}-annual. Turn on only after those secrets hold Price IDs."
  default     = false
}

variable "self_signup_enabled" {
  type        = bool
  description = "Let a verified Auth0 sign-in from an unknown email create its own tenant (SSO_SELF_SIGNUP_ENABLED). Null keeps the backend's default: off on staging (only existing and invited users), on elsewhere."
  default     = null
  nullable    = true
}

variable "audit_archive_lock_mode" {
  type        = string
  description = "Object lock mode on the audit archive bucket. GOVERNANCE: a principal granted s3:BypassGovernanceRetention can still remove a segment early (the task role is not). COMPLIANCE: nobody, the account root included, can remove one before its retention ends, and the setting cannot be relaxed later; choose it only once the account and retention period are settled."
  default     = "GOVERNANCE"

  validation {
    condition     = contains(["GOVERNANCE", "COMPLIANCE"], var.audit_archive_lock_mode)
    error_message = "audit_archive_lock_mode must be GOVERNANCE or COMPLIANCE."
  }
}

variable "audit_archive_retention_days" {
  type        = number
  description = "Days each audit archive segment stays locked. Matches the audit_log retention in services/api/governance/security/retention.py (2555 days, about 7 years)."
  default     = 2555

  validation {
    condition     = var.audit_archive_retention_days >= 1
    error_message = "audit_archive_retention_days must be at least 1."
  }
}
