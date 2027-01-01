variable "environment" {
  type        = string
  description = "Deployment environment"
}

variable "project" {
  type        = string
  description = "Project name"
}

variable "vpc_id" {
  type        = string
  description = "VPC ID"
}

# Subnets for the task ENIs, as {"<tier>/<az>" = subnet-id} — the shape
# module.vpc.workload_subnets_by_tier publishes. It is a map rather than a
# list because the key names the tier and is known at plan time, which is what
# lets tests/profile_plan.tftest.hcl pin task placement per profile; a subnet
# ID is unknown until apply and can pin nothing.
#
# There is deliberately NO private_subnet_ids variable any more. This module
# must not be able to reach for the private tier on its own: with
# network_egress_mode = "public_ip" there is no NAT Gateway, the private route
# tables carry no 0.0.0.0/0 route, and a task placed there cannot pull from
# ECR at all. The caller owns that decision and passes the result.
variable "task_subnets" {
  type        = map(string)
  description = "Subnets for ECS task ENIs, keyed \"<tier>/<az>\". Must be the public tier whenever assign_public_ip is true."

  validation {
    condition     = length(var.task_subnets) > 0
    error_message = "task_subnets must name at least one subnet; an ECS service with no subnet cannot be created."
  }

  validation {
    condition = alltrue([
      for key in keys(var.task_subnets) : can(regex("^(public|private)/", key))
    ])
    error_message = "task_subnets keys must be \"public/<az>\" or \"private/<az>\"; the isolated tier has no route out and must never host a task."
  }
}

variable "ecs_sg_id" {
  type        = string
  description = "Security group ID for ECS tasks"
}

variable "ecr_backend_url" {
  type        = string
  description = "ECR repository URL for aether-backend"
}

variable "backend_image_digest" {
  type        = string
  description = "Immutable sha256 digest for the backend image used by API and runtime roles"
  validation {
    condition     = can(regex("^sha256:[0-9a-f]{64}$", var.backend_image_digest))
    error_message = "backend_image_digest must be an immutable sha256 digest."
  }
}

variable "runtime_services" {
  type = map(object({
    roles         = list(string)
    cpu           = number
    memory        = number
    desired_count = number
    capacity_provider = object({
      base       = string
      base_count = number
      surge      = string
    })
    autoscaling = object({
      min_capacity         = number
      max_capacity         = number
      metric               = string
      cooldown_seconds     = number
      queue_depth_target   = optional(number)
      request_count_target = optional(number)
    })
  }))
  description = <<-EOT
    Non-API runtime SERVICES, derived from the selected profile's schema-v2
    `services:` map in config/runtime_deployment.yaml (see root profiles.tf).

    The unit here is one ECS service + one task definition, NOT one logical
    role: `roles` names the logical roles that single task hosts, which is one
    role in a `dedicated` profile and eight in a `consolidated` one. The map
    KEY is the AETHER_ROLE token the container boots with, so a consolidated
    entry is keyed `lean-worker` (an execution group in
    services/api/workers/runtime/roles.py) rather than by any role it contains.

    The api service is absent by construction: it is served by the -backend
    service, the one load-bearing naming exception in the matrix.
  EOT
  validation {
    condition     = !contains(keys(var.runtime_services), "api") && !contains(keys(var.runtime_services), "all")
    error_message = "runtime_services must contain non-api runtime services only; api is served by the -backend service and `all` is the local single-process token, never deployable."
  }
  validation {
    # A service hosting no role would boot a task with an AETHER_ROLE that
    # expands to nothing: it would start, pass no work, and consume nothing.
    condition     = alltrue([for cfg in var.runtime_services : length(cfg.roles) > 0])
    error_message = "every runtime service must declare at least one logical role in `roles`."
  }
  validation {
    # `alb-request-count-per-target` needs a target group to measure, and no
    # non-api runtime service registers with the ALB — only the -backend
    # service does. Rejecting it here fails the plan loudly instead of
    # provisioning a scaling target that silently never scales.
    condition     = alltrue([for cfg in var.runtime_services : cfg.autoscaling.metric == "sqs-queue-depth"])
    error_message = "a non-api runtime service registers with no load balancer, so its autoscaling metric must be sqs-queue-depth."
  }
}

variable "ecr_ml_url" {
  type        = string
  description = "ECR repository URL for aether-ml-serving (unused when enable_dedicated_ml = false)"
  default     = ""
}

variable "ml_image_digest" {
  type        = string
  description = "Immutable sha256 digest for the optional ML serving image (empty string when enable_dedicated_ml = false)"
  default     = ""
  # Profiles without dedicated ML have no ML image to pin, so the empty string
  # is accepted; any non-empty value must still be an immutable digest.
  validation {
    condition     = var.ml_image_digest == "" || can(regex("^sha256:[0-9a-f]{64}$", var.ml_image_digest))
    error_message = "ml_image_digest must be an immutable sha256 digest."
  }
}

variable "alb_backend_tg_arn" {
  type        = string
  description = "ARN of the ALB target group for the backend service"
}

variable "alb_ml_tg_arn" {
  type        = string
  description = "ARN of the ALB target group for ml-serving (empty string when enable_dedicated_ml = false)"
  default     = ""
}

variable "secret_arns" {
  type        = map(string)
  description = "Map of secret name to Secrets Manager ARN"
}

variable "companion_secret_arns" {
  type        = map(string)
  description = "ARNs of companion *-previous secrets populated by the rotation Lambda (jwt-secret-previous, byok-encryption-key-previous)"
  default     = {}
}

variable "secret_kms_key_arns" {
  type        = list(string)
  description = "Customer-managed KMS key ARNs used to encrypt the Secrets Manager credentials mounted into ECS tasks"
  default     = []

  validation {
    condition = alltrue([
      for arn in var.secret_kms_key_arns : can(regex("^arn:aws:kms:[a-z0-9-]+:[0-9]{12}:key/[0-9a-f-]+$", arn))
    ])
    error_message = "secret_kms_key_arns must contain concrete customer-managed KMS key ARNs."
  }
}

variable "database_host" {
  type        = string
  description = "Database writer endpoint injected alongside the AWS-managed credential secret"
  default     = ""
}

variable "database_port" {
  type        = number
  description = "Database port injected alongside the AWS-managed credential secret"
  default     = 5432
}

variable "database_name" {
  type        = string
  description = "Database name injected alongside the AWS-managed credential secret"
  default     = "aether"
}

variable "kyber_app_url" {
  type        = string
  description = "Canonical Kyber operator-console origin used for workforce OIDC and WebAuthn runtime configuration"

  validation {
    condition     = can(regex("^https://[^/]+/?$", trimspace(var.kyber_app_url)))
    error_message = "kyber_app_url must be an HTTPS origin without a path."
  }
}

variable "api_base_url" {
  type        = string
  description = "Canonical HTTPS API origin used as the backend OAuth callback origin"

  validation {
    condition     = can(regex("^https://[^/]+/?$", trimspace(var.api_base_url)))
    error_message = "api_base_url must be an HTTPS origin without a path."
  }
}

variable "kyber_bootstrap_founder_email" {
  type        = string
  description = "Kyber founder email for founder-on-first-sign-in (empty disables it)."
  default     = ""
}

variable "kyber_google_hosted_domain" {
  type        = string
  description = "Google Workspace hosted domain enforced by the backend-owned Kyber OIDC flow"
  default     = "olympuslabsml.com"

  validation {
    condition     = can(regex("^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\\.[a-z]{2,}$", lower(trimspace(var.kyber_google_hosted_domain))))
    error_message = "kyber_google_hosted_domain must be a concrete DNS domain such as olympuslabsml.com."
  }
}

variable "deployment_profile" {
  type        = string
  description = "Canonical deployment profile passed to the hosted backend runtime."
}

variable "auth0_domain" {
  type        = string
  description = "Auth0 tenant domain passed to the hosted backend token validator."
}

variable "auth0_api_audience" {
  type        = string
  description = "Auth0 API audience passed to the hosted backend token validator."
}

variable "auth0_mcp_audience" {
  type        = string
  description = "Exact delegated MCP OAuth resource audience, empty when the MCP service is disabled."
  default     = ""
}

variable "enable_access_continuations" {
  type        = bool
  description = "Enable the existing continuation routes on the public API task; default off."
  default     = false
}

variable "enable_agent_deployment_registry" {
  type        = bool
  description = "Set AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED=true on API and worker tasks for non-staging profiles (staging gets it from the release manifest's task_environment)."
  default     = false
}

variable "mcp_service_assertion_secret_arn" {
  type        = string
  description = "Secrets Manager version ARN of the private MCP-to-API HMAC key; mounted only into the API task."
  default     = ""
}

variable "aether_app_url" {
  type        = string
  description = "Canonical Aether customer-app origin used by backend email and billing links."
}

variable "first_admin_bootstrap_email" {
  type        = string
  description = "Approved operator email used by the staging-only first-admin bootstrap route. Empty outside the pilot lane."
  default     = ""
}

variable "platform_operator_emails" {
  type        = list(string)
  description = "Emails that join the platform operator tenant as owner on a verified sign-in. Empty outside the pilot lane."
  default     = []
}

variable "platform_operator_tenant_ids" {
  type        = list(string)
  description = "Tenant ids that run the platform; the only tenants admitted to admin and diagnostics routes besides Kyber operators."
  default     = []
}

variable "deployment_lane" {
  type        = string
  description = "Deployment overlay selected by the reviewed staging plan."
  default     = "full"

  validation {
    condition     = contains(["full", "pilot"], var.deployment_lane)
    error_message = "deployment_lane must be full or pilot."
  }
}

variable "identity_verification_secrets_enabled" {
  type        = bool
  description = "Mount identity verification key secrets into ECS tasks after their current versions have been populated."
  default     = false
}

variable "feature_secrets_enabled" {
  type        = list(string)
  description = "Optional feature key secrets (aether/<name>) to mount into every backend task. List one only after its secret holds a current value."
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

variable "stripe_billing_enabled" {
  type        = bool
  description = "Whether the task receives the complete self-service Stripe billing contract."
  default     = false
}

variable "stripe_annual_prices_enabled" {
  type        = bool
  description = "Mount the yearly Beta, Gamma and Delta Stripe Price IDs (aether/stripe-price-*-annual). Turn on only after those secrets are populated."
  default     = false
}

variable "stripe_checkout_success_url" {
  type        = string
  description = "Stripe Checkout success URL for the customer-facing Aether app."
  default     = ""
}

variable "stripe_checkout_cancel_url" {
  type        = string
  description = "Stripe Checkout cancellation URL for the customer-facing Aether app."
  default     = ""
}

variable "stripe_portal_return_url" {
  type        = string
  description = "Stripe Billing Portal return URL for the customer-facing Aether app."
  default     = ""
}

# The backend (api) task's sizing, baseline and autoscaling envelope carry no
# defaults on purpose. They come from the api service in the schema-v2runtime
# matrix via the root's local.api_* values, and a default here would be a
# second source of truth for a number the matrix already states — exactly the
# divergence that let one plan run a differently sized API than the one reviewed.

variable "backend_cpu" {
  type        = number
  description = "CPU units for the backend task (config/runtime_deployment.yaml -> profiles.<p>.services.api.cpu)"
}

variable "backend_memory" {
  type        = number
  description = "Memory in MiB for the backend task (…services.api.memory)"
}

variable "backend_capacity_provider" {
  type = object({
    base       = string
    base_count = number
    surge      = string
  })
  description = <<-EOT
    Capacity providers for the backend service: `base_count` guaranteed tasks on
    `base`, everything above that floor on `surge`
    (…services.api.capacity_provider). The matrix pins api to FARGATE for both,
    because a Spot reclaim on the public request path is not worth the discount;
    scripts/release/check_delivery_topology.py enforces that as policy.
  EOT
}

variable "ml_cpu" {
  type        = number
  description = "CPU units for the ml-serving task"
  default     = 2048
}

variable "ml_memory" {
  type        = number
  description = "Memory in MiB for the ml-serving task"
  default     = 4096
}

variable "backend_desired_count" {
  type        = number
  description = <<-EOT
    Baseline task count for the backend service (…services.api.desired_count,
    already multiplied by the staging wake/sleep state). Distinct from
    backend_min_capacity, which is the autoscaling floor: the matrix declares
    both and they are equal today, but conflating them would silently redefine
    one of them the first time they diverge.
  EOT
}

variable "backend_min_capacity" {
  type        = number
  description = "Autoscaling floor for the backend service (…services.api.autoscaling.min_capacity)"
}

variable "backend_max_capacity" {
  type        = number
  description = "Autoscaling ceiling for the backend service (…services.api.autoscaling.max_capacity)"
}

variable "ml_min_capacity" {
  type        = number
  description = "Minimum running tasks for ml-serving"
  default     = 1
}

variable "ml_max_capacity" {
  type        = number
  description = "Maximum running tasks for ml-serving"
  default     = 10
}

variable "log_retention_days" {
  type        = number
  description = "CloudWatch log group retention in days"
  default     = 30
}

variable "redis_host" {
  type        = string
  description = "ElastiCache Redis primary endpoint hostname (empty string = DynamoDB cache backend)"
  default     = ""
}

variable "redis_port" {
  type        = number
  description = "ElastiCache Redis port"
  default     = 6379
}

variable "kafka_bootstrap_servers" {
  type        = string
  description = "MSK Kafka TLS bootstrap broker string (empty string = SQS event broker)"
  default     = ""
}

variable "sqs_queue_url" {
  type        = string
  description = "SQS events queue URL (used when EVENT_BROKER=sns_sqs; empty string falls back to Kafka)"
  default     = ""
}

variable "dynamodb_cache_table" {
  type        = string
  description = "DynamoDB table name for the shared cache (used when non-empty; falls back to Redis)"
  default     = ""
}

variable "sqs_queue_arn" {
  type        = string
  description = "SQS events queue ARN (used for IAM policy scoping; empty string = no SQS permissions)"
  default     = ""
}

variable "sqs_role_queue_urls" {
  type        = map(string)
  description = "Consumer role -> dedicated SNS-subscribed queue URL. Consumer roles receive their own queue; other roles fall back to the shared events queue."
  default     = {}
}

variable "sqs_role_queue_arns" {
  type        = map(string)
  description = "Consumer role -> dedicated queue ARN (IAM policy scoping)"
  default     = {}
}

# Dead-letter destinations. These are required, not decorative: the runtime no
# longer falls back to re-publishing a poison message onto the SOURCE queue —
# that fallback re-received the copy, matched no handler and deleted it, losing
# the event silently — so it raises when it has no DLQ to write to.
variable "sqs_dlq_url" {
  type        = string
  description = "Shared events dead-letter queue URL — the SQS_DLQ_QUEUE_URL fallback for a service whose key owns no dedicated DLQ"
  default     = ""
}

variable "sqs_dlq_arn" {
  type        = string
  description = "Shared events dead-letter queue ARN (IAM policy scoping)"
  default     = ""
}

variable "sqs_role_dlq_queue_urls" {
  type        = map(string)
  description = "Consumer role -> dedicated dead-letter queue URL, mirroring sqs_role_queue_urls key for key"
  default     = {}

  # The runtime fails fast when a role's DLQ URL equals its queue URL, because
  # that configuration dead-letters into the queue it is draining and loops. It
  # cannot arise from modules/sqs (the two queues differ by a "-dlq" name
  # suffix), and this makes that structural fact a checked one rather than an
  # assumed one. Queue URLs are unknown until apply, so the check runs then.
  validation {
    condition = alltrue([
      for role, url in var.sqs_role_dlq_queue_urls :
      !contains(values(var.sqs_role_queue_urls), url)
    ])
    error_message = "A role's dead-letter queue URL is also a role queue URL; dead-lettering there would redeliver the poison message forever."
  }
}

variable "sqs_role_dlq_queue_arns" {
  type        = map(string)
  description = "Consumer role -> dedicated dead-letter queue ARN. Without sqs:SendMessage on these the task cannot dead-letter at all."
  default     = {}
}

variable "sns_topic_arn" {
  type        = string
  description = "SNS fanout topic ARN. When set with the SQS broker, producers publish to SNS so every per-role queue receives the event (empty string = direct SQS publish)."
  default     = ""
}

variable "dynamodb_cache_table_arn" {
  type        = string
  description = "DynamoDB cache table ARN (used for IAM policy scoping; empty string = no DynamoDB permissions)"
  default     = ""
}

variable "object_store_bucket" {
  type        = string
  description = "Backend object store bucket, injected as STORAGE_OBJECT_BUCKET (empty string = not set; the erasure journal then reports not_configured)"
  default     = ""
}

variable "object_store_bucket_arn" {
  type        = string
  description = "Backend object store bucket ARN (used for IAM policy scoping; empty string = no S3 permissions)"
  default     = ""
}

variable "audit_archive_bucket" {
  type        = string
  description = "Audit archive bucket (object lock on), injected as STORAGE_AUDIT_ARCHIVE_BUCKET (empty string = not set; no write-once audit copy is kept)"
  default     = ""
}

variable "audit_archive_bucket_arn" {
  type        = string
  description = "Audit archive bucket ARN (used for IAM policy scoping; empty string = no permissions)"
  default     = ""
}

variable "neptune_endpoint" {
  type        = string
  description = "Neptune cluster writer endpoint (empty string = in-memory fallback)"
  default     = ""
}

variable "ml_serving_url" {
  type        = string
  description = "Internal URL for the ML serving service (empty string = unreachable fallback)"
  default     = ""
}

variable "ml_serving_inline" {
  type        = bool
  description = "When true, ML serving is handled in-process by the backend (ML_SERVING_INLINE=true). Advertises the runtime mode to the application only; whether the dedicated aether-ml-serving resources exist is controlled by enable_dedicated_ml."
  default     = false
}

# --------------------------------------------------------------------------
# Deployment profile gating
#
# Resource toggles and backend selectors derived from var.deployment_profile
# in the root module (see profiles.tf and config/deployment_profiles.yaml).
# Everything defaults to the lean profile so an un-wired caller never
# provisions a cost-gated component by accident.
# --------------------------------------------------------------------------

variable "enable_elasticache" {
  type        = bool
  description = "ElastiCache Redis is part of the profile. Gates the REDIS_PASSWORD secret mapping and the Redis AUTH token read permission; without it the ElastiCache module can be deleted outright."
  default     = false
}

variable "enable_msk" {
  type        = bool
  description = "MSK is part of the profile. Kafka broker configuration is only injected into tasks when this is true and event_broker = kafka."
  default     = false
}

variable "enable_neptune" {
  type        = bool
  description = "Neptune is part of the profile. Gates the neptune-db IAM statement on the task role."
  default     = false
}

variable "enable_dedicated_ml" {
  type        = bool
  description = "Create the dedicated aether-ml-serving log group, task definition, service and autoscaling. When false those resources do not exist at all (they are not merely scaled to zero)."
  default     = false
}

variable "event_broker" {
  type        = string
  description = "Explicit event broker selection (EVENT_BROKER). Replaces the previous 'sqs_queue_url is non-empty' sentinel."
  default     = "sns_sqs"
  validation {
    condition     = contains(["sns_sqs", "kafka"], var.event_broker)
    error_message = "event_broker must be one of: sns_sqs, kafka."
  }
}

variable "cache_backend" {
  type        = string
  description = "Explicit cache backend selection (CACHE_BACKEND). Replaces the previous 'dynamodb_cache_table is non-empty' sentinel."
  default     = "dynamodb"
  validation {
    condition     = contains(["dynamodb", "redis"], var.cache_backend)
    error_message = "cache_backend must be one of: dynamodb, redis."
  }
}

variable "graph_backend" {
  type        = string
  description = "Explicit graph backend selection (GRAPH_BACKEND). NEPTUNE_ENDPOINT is only injected when this is neptune."
  default     = "postgres"
  validation {
    condition     = contains(["postgres", "neptune"], var.graph_backend)
    error_message = "graph_backend must be one of: postgres, neptune."
  }
}

variable "analytics_backend" {
  type        = string
  description = "Explicit analytics backend selection (ANALYTICS_BACKEND)."
  default     = "postgres"
  validation {
    condition     = contains(["postgres", "clickhouse"], var.analytics_backend)
    error_message = "analytics_backend must be one of: postgres, clickhouse."
  }
}

variable "api_cors_origins" {
  type        = string
  description = "Comma-separated browser origins allowed to call the API."
  default     = ""
}

variable "cors_preview_origin_suffix" {
  type        = string
  description = "Host suffix of per-PR frontend previews (the preview Amplify app's default domain), injected as CORS_PREVIEW_ORIGIN_SUFFIX. Empty disables preview origins."
  default     = ""
}

variable "credential_kms_key_id" {
  type        = string
  description = "KMS CMK key id for provider-credential envelope encryption (modules/kms_credentials). Injected as CREDENTIAL_KMS_KEY_ID so the AwsKmsEnvelopeCredentialCipher resolves its key. Empty string when the profile provisions no such key (there is no such cloud profile today)."
  default     = ""
}

variable "assign_public_ip" {
  type        = bool
  description = "Assign a public IP to every task ENI. Required when tasks run in public subnets with no NAT gateway; false for private subnets reaching AWS through NAT or VPC endpoints."
  default     = false
}

variable "email_enabled" {
  type        = bool
  description = "Whether tasks send transactional email through SES."
  default     = false
}

variable "email_sender_domain" {
  type        = string
  description = "Verified SES domain identity; the From address is noreply@ this domain and the task role may send only from it."
  default     = "olympuslabsml.com"
}

variable "lead_notification_email" {
  type        = string
  description = "Inbox that receives contact and pilot-request notifications."
  default     = "team@olympuslabsml.com"
}

variable "self_signup_enabled" {
  type        = bool
  description = "Set SSO_SELF_SIGNUP_ENABLED: a verified Auth0 sign-in from an unknown email provisions its own tenant."
  default     = false
}
