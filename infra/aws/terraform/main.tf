# ============================================================================
# AETHER — Root Module
# Orchestrates all infrastructure modules for the AETHER platform.
#
# Deployment order:
#   1. VPC (network foundation)
#   2. ECR  (container registries — needed before ECS task defs)
#   3. Secrets Manager (secret placeholders — ECS references ARNs)
#   4. Data stores: Aurora, DynamoDB, SQS/SNS always; ElastiCache, MSK,
#      Neptune and legacy RDS only when the deployment profile enables them
#   5. ALB (load balancer — ECS services register targets)
#   6. ECS (compute — references ALB target groups + secret ARNs)
#   7. Monitoring (references ECS cluster + ALB)
#
# Profile gating: the enable_* locals in profiles.tf drive `count` on the
# optional data stores. Because a counted module's outputs become a list, no
# consumer below reads those module outputs directly — everything goes through
# the normalized connection locals in section 4z, which collapse an absent
# backend to "" rather than to null or to an index error.
# ============================================================================

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}

# Application Auto Scaling's TagResource call can race the eventual
# registration of a newly-created scalable target. The ECS module uses this
# untagged provider only for scalable-target resources; all other AWS
# resources retain the canonical default tags above.
provider "aws" {
  alias  = "untagged"
  region = var.aws_region
}

# ---------------------------------------------------------------------------
# AZ Discovery
# ---------------------------------------------------------------------------

data "aws_availability_zones" "available" {
  state = "available"
}

# ---------------------------------------------------------------------------
# 1. VPC
# ---------------------------------------------------------------------------

module "vpc" {
  source = "./modules/vpc"

  environment        = var.environment
  project            = var.project
  vpc_cidr           = var.vpc_cidr
  availability_zones = slice(data.aws_availability_zones.available.names, 0, 3)

  # "none" for staging/production: tasks egress via a public IP on the
  # task ENI, so the profile pays for no NAT Gateway or EIP at all.
  nat_mode = local.nat_mode

  # Data-store security groups follow the data stores. A lean VPC carries no
  # security group for a backend it does not run.
  enable_redis_sg   = local.enable_elasticache
  enable_msk_sg     = local.enable_msk
  enable_neptune_sg = local.enable_neptune
}

# ---------------------------------------------------------------------------
# 2. ECR Repositories
# ---------------------------------------------------------------------------

module "ecr" {
  source = "./modules/ecr"

  environment                  = var.environment
  project                      = var.project
  enable_access_mcp_repository = var.enable_access_mcp_repository
  repository_encryption_types  = var.ecr_repository_encryption_types
  repository_tag_mutabilities  = var.ecr_repository_tag_mutabilities
}

# ---------------------------------------------------------------------------
# 3. Secrets Manager
# ---------------------------------------------------------------------------

module "secrets" {
  source = "./modules/secrets"

  environment = var.environment
  project     = var.project
}

# A dedicated, randomly generated service assertion key prevents public REST
# callers from replaying an MCP-audience bearer directly to the backend. Only
# the customer MCP task and API task receive this secret at container start.
resource "random_id" "access_mcp_service_assertion" {
  count       = var.enable_access_mcp_oauth ? 1 : 0
  byte_length = 32
}

resource "aws_secretsmanager_secret" "access_mcp_service_assertion" {
  count                   = var.enable_access_mcp_oauth ? 1 : 0
  name                    = "aether/access-mcp-service-assertion"
  description             = "HMAC boundary between the hosted customer MCP service and Aether API"
  kms_key_id              = module.secrets.kms_key_arn
  recovery_window_in_days = 30
}

resource "aws_secretsmanager_secret_version" "access_mcp_service_assertion" {
  count         = var.enable_access_mcp_oauth ? 1 : 0
  secret_id     = aws_secretsmanager_secret.access_mcp_service_assertion[0].id
  secret_string = random_id.access_mcp_service_assertion[0].hex
}

# ---------------------------------------------------------------------------
# 3a. Provider-credential envelope-encryption CMK (modules/kms_credentials)
#
# A dedicated customer-managed CMK for the durable, envelope-encrypted provider
# credential authority. Deliberately separate from the Secrets Manager CMK
# above: that key encrypts static secret stubs, this one is the root of trust
# for every per-tenant provider credential the AwsKmsEnvelopeCredentialCipher
# writes, and the two carry different rotation, access and blast-radius
# profiles. The key id is handed to module.ecs, which surfaces it to every task
# as CREDENTIAL_KMS_KEY_ID; the task role's least-privilege crypto grant is
# attached at the end of section 6.
#
# task_role_arns is deliberately NOT passed here. The ECS task role lives inside
# module.ecs, and module.ecs consumes this module's key_id for
# CREDENTIAL_KMS_KEY_ID — passing the task role ARN in would close a module
# cycle (kms needs ecs's role arn; ecs needs kms's key id). The binding grant
# is therefore the iam_policy_json output attached via aws_iam_role_policy
# below; its kms:EncryptionContextKeys condition constrains calls to exactly
# the five-key {tenant_id, provider, environment, slot_name, credential_version}
# context, and the key policy's EnableIAMRootPermissions statement keeps that
# IAM identity policy authoritative for this key.
# ---------------------------------------------------------------------------

module "kms_credentials" {
  source = "./modules/kms_credentials"
  count  = var.enable_credential_kms ? 1 : 0

  environment         = var.environment
  project             = var.project
  key_admin_role_arns = var.kms_key_admin_role_arns
}

# ---------------------------------------------------------------------------
# 4a. RDS Postgres — legacy, never provisioned by a fresh plan
#
# Aurora Serverless v2 (E3) is the active database in every profile, so
# local.enable_legacy_rds is a literal false — a shape
# scripts/release/check_cost_policy_terraform.py requires — and this count is
# therefore always 0.
#
# WHAT THAT MEANS FOR A WORKSPACE THAT ALREADY APPLIED AN RDS INSTANCE, stated
# exactly, because the previous comment here claimed the opposite: this count
# does NOT keep an applied instance managed. moved.tf only relocates the state
# address to module.rds[0]; a count of 0 then plans a destroy of it. What stops
# that destroy is `lifecycle { prevent_destroy = true }` on
# aws_db_instance.this and aws_kms_key.rds inside modules/rds — the KMS key
# encrypts both the storage and the final snapshot, so losing it loses the
# snapshot too. Terraform therefore FAILS THE PLAN rather than destroying
# either, and the workspace stays blocked until an operator follows
# DECOMMISSION.md: release the instance from state (`terraform state rm
# 'module.rds[0]'`, or a `removed` block with `lifecycle { destroy = false }`)
# and retire it as a separate, explicitly approved change.
#
# Re-adopting a legacy instance as MANAGED infrastructure is deliberately not
# possible from a variable: legacy_rds is a forbidden resource in all four
# profiles' cost policy, so a plan containing one is a policy violation by
# construction, not an operational mode.
# ---------------------------------------------------------------------------

module "rds" {
  source = "./modules/rds"
  count  = local.enable_legacy_rds ? 1 : 0

  environment           = var.environment
  project               = var.project
  vpc_id                = module.vpc.vpc_id
  subnet_ids            = module.vpc.isolated_subnet_ids
  rds_sg_id             = module.vpc.rds_sg_id
  db_instance_class     = var.db_instance_class
  db_name               = var.db_name
  multi_az              = var.db_multi_az
  allocated_storage     = var.db_allocated_storage
  max_allocated_storage = var.db_max_allocated_storage
}

# ---------------------------------------------------------------------------
# 4a-E3. Aurora Serverless v2 (replaces RDS as the active database)
# Reuses the rds_sg_id (same port 5432, same network rules).
# ---------------------------------------------------------------------------

module "aurora" {
  source = "./modules/aurora"
  count  = local.enable_aurora ? 1 : 0
  providers = {
    aws          = aws
    aws.untagged = aws.untagged
  }

  environment  = var.environment
  project      = var.project
  vpc_id       = module.vpc.vpc_id
  subnet_ids   = module.vpc.isolated_subnet_ids
  aurora_sg_id = module.vpc.rds_sg_id
  db_name      = var.db_name
  min_acu      = var.aurora_min_acu
  max_acu      = var.aurora_max_acu
  # Staging uses the provider-supported Serverless v2 auto-pause field. Warm
  # production profiles leave this null and keep their configured floor.
  auto_pause_seconds = var.environment == "staging" ? 300 : null
  # The separately created legacy staging cluster is retained, but staging
  # must own its auto-pause configuration in Terraform so it cannot silently
  # return to a permanent 0.5-ACU floor.
  manage_legacy_staging_cluster = var.deployment_profile == "staging"

  backup_retention_days = var.aurora_backup_retention_days
  # Staging is persistent state too: the reviewed lifecycle sleeps ECS, it
  # does not authorize destroying the database. Keep the AWS-side guard on
  # alongside Terraform's prevent_destroy backstop.
  deletion_protection = var.environment == "production" || var.environment == "staging"
  express_mode        = var.aurora_express_mode
}

# The cluster predates Terraform ownership and is deliberately imported by the
# confirmation-gated staging-state-reconcile workflow. The subsequent normal
# promotion plan is the only operation that changes its Serverless v2 scale
# floor; this resource is not a new database and must never be created or
# destroyed by Terraform.

# ---------------------------------------------------------------------------
# 4b. ElastiCache Redis — not provisioned by either profile (enable_elasticache is false).
# The cost-capped profiles cache in DynamoDB (4b-E1) and provision nothing
# here; local.cache_backend tells the running task which one is authoritative.
# ---------------------------------------------------------------------------

module "elasticache" {
  source = "./modules/elasticache"
  count  = local.enable_elasticache ? 1 : 0

  environment     = var.environment
  project         = var.project
  vpc_id          = module.vpc.vpc_id
  subnet_ids      = module.vpc.isolated_subnet_ids
  redis_sg_id     = module.vpc.redis_sg_id
  node_type       = var.redis_node_type
  num_cache_nodes = var.redis_num_cache_nodes
}

# ---------------------------------------------------------------------------
# 4b-E1. DynamoDB cache table (replaces ElastiCache as active backend)
# ---------------------------------------------------------------------------

module "dynamodb_cache" {
  source = "./modules/dynamodb_cache"

  environment = var.environment
  project     = var.project
}

# ---------------------------------------------------------------------------
# 4c. MSK Kafka — not provisioned by either profile (enable_msk is false).
# The cost-capped profiles publish through SNS→SQS (4c-E1); local.event_broker
# tells the running task which broker is authoritative.
# ---------------------------------------------------------------------------

module "msk" {
  source = "./modules/msk"
  count  = local.enable_msk ? 1 : 0

  environment          = var.environment
  project              = var.project
  vpc_id               = module.vpc.vpc_id
  subnet_ids           = module.vpc.isolated_subnet_ids
  msk_sg_id            = module.vpc.msk_sg_id
  broker_instance_type = var.msk_broker_instance_type
  kafka_version        = var.msk_kafka_version
  broker_count         = var.msk_broker_count
  broker_volume_size   = var.msk_broker_volume_size
}

# ---------------------------------------------------------------------------
# 4c-E1. SQS + SNS fanout (replaces MSK as active event broker)
# ---------------------------------------------------------------------------

module "sqs" {
  source = "./modules/sqs"

  environment = var.environment
  project     = var.project
}

# ---------------------------------------------------------------------------
# 4d. Neptune (Graph DB) — not provisioned by either profile (enable_neptune is false).
# The cost-capped profiles keep the graph in Aurora Postgres; see
# local.graph_backend.
# ---------------------------------------------------------------------------

module "neptune" {
  source = "./modules/neptune"
  count  = local.enable_neptune ? 1 : 0

  environment    = var.environment
  project        = var.project
  vpc_id         = module.vpc.vpc_id
  subnet_ids     = module.vpc.isolated_subnet_ids
  neptune_sg_id  = module.vpc.neptune_sg_id
  instance_class = var.neptune_instance_class
  cluster_size   = var.neptune_cluster_size
}

# ---------------------------------------------------------------------------
# 4z. Normalized data-store connection surface
#
# Every consumer of a profile-gated data store reads these locals, never the
# module output, because a counted module's outputs are a list and indexing an
# absent one is an error.
#
# The idiom is deliberate: `try(module.x[0].out, "")`, not
# `try(one(module.x[*].out), "")`. `one([])` returns null and `try` only traps
# errors, so the one()-form yields null and silently feeds a null into a
# string input. Indexing the empty list raises, so `try` actually fires and the
# fallback is the empty string the ECS/monitoring modules expect. Unknown
# values still propagate normally because the counts are known at plan time.
# ---------------------------------------------------------------------------

locals {
  # ElastiCache Redis (absent unless local.cache_backend == "redis").
  redis_host            = try(split(":", module.elasticache[0].primary_endpoint)[0], "")
  redis_port            = try(module.elasticache[0].port, 6379)
  redis_auth_secret_arn = try(module.elasticache[0].auth_token_secret_arn, "")

  # AWS-managed RDS/Aurora credential secrets contain username/password only.
  # Keep the connection endpoint and database name as ordinary task
  # environment values sourced from the provisioned database outputs; the
  # entrypoint combines them with the mounted secret at runtime.
  database_host = try(module.aurora[0].cluster_endpoint, local.legacy_rds_endpoint)
  database_port = try(
    module.aurora[0].port,
    local.legacy_rds_port > 0 ? local.legacy_rds_port : 5432,
  )
  database_name = try(
    module.aurora[0].db_name,
    local.legacy_rds_db_name != "" ? local.legacy_rds_db_name : var.db_name,
  )

  # MSK Kafka (absent unless local.event_broker == "kafka").
  kafka_bootstrap_servers = try(module.msk[0].bootstrap_brokers_tls, "")

  # Neptune (absent unless local.graph_backend == "neptune").
  neptune_endpoint = try(module.neptune[0].cluster_endpoint, "")

  # Legacy RDS. Always absent on a fresh plan; kept so the root outputs stay
  # index-safe for a state that still carries an adopted instance.
  legacy_rds_endpoint = try(module.rds[0].endpoint, "")
  legacy_rds_port     = try(module.rds[0].port, 0)
  legacy_rds_db_name  = try(module.rds[0].db_name, "")

  # CloudWatch alarm dimensions for the gated stores.
  #
  # These MUST be configuration-derived, not read back from the module output.
  # modules/monitoring gates each alarm with
  # `count = var.enable_x && var.x_id != "" ? 1 : 0`, and a resource attribute
  # is unknown until apply — feeding one in makes the count unplannable and
  # `terraform plan` fails outright on the first apply of a workspace
  # that enables one of these stores. Each string below reproduces the identifier its module
  # configures, so the value is known at plan and equal to the real one.
  # Keep in sync with modules/{elasticache,msk,neptune}/main.tf.
  elasticache_replication_group_id = local.enable_elasticache ? "${lower(var.project)}-${var.environment}-redis" : ""
  msk_cluster_name                 = local.enable_msk ? "${lower(var.project)}-${var.environment}-kafka" : ""
  neptune_cluster_id               = local.enable_neptune ? "${lower(var.project)}-${var.environment}-neptune" : ""

  # Same reasoning, plus: CloudWatch's QueueName dimension needs the queue NAME
  # and modules/sqs exposes only URLs and ARNs. Keep in sync with
  # modules/sqs/main.tf.
  sqs_queue_name = "${var.project}-${var.environment}-events"
  sqs_dlq_name   = "${var.project}-${var.environment}-events-dlq"
}

# ---------------------------------------------------------------------------
# 5. ALB (Application Load Balancer)
# ---------------------------------------------------------------------------

module "alb" {
  source = "./modules/alb"

  environment         = var.environment
  project             = var.project
  vpc_id              = module.vpc.vpc_id
  public_subnet_ids   = module.vpc.public_subnet_ids
  alb_sg_id           = module.vpc.alb_sg_id
  acm_certificate_arn = var.acm_certificate_arn

  # The ML target group and the /v1/ml/* listener rule live here, not in
  # modules/ecs, so they need the same gate as the service that registers with
  # them. Without it a lean plan still creates a forbidden, permanently empty
  # dedicated-ML target group.
  enable_dedicated_ml               = local.enable_dedicated_ml
  enable_access_mcp                 = var.enable_access_mcp
  access_mcp_path                   = var.access_mcp_path
  staging_listener_target_group_arn = var.staging_listener_target_group_arn
}

# ---------------------------------------------------------------------------
# 6. ECS (Fargate)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# ECS task network placement
#
# This is an EGRESS decision, not a security one, and getting it wrong makes
# the very first apply of a cost-capped profile fail outright:
#
#   network_egress_mode = "public_ip"  ->  nat_mode = "none"
#     -> modules/vpc creates no NAT Gateway, so aws_route.private_nat has
#        count 0 and the private route tables carry NO 0.0.0.0/0 route at all.
#     -> a task ENI in a private subnet has no path to ECR, Secrets Manager or
#        CloudWatch. assign_public_ip is inert there: the public IP is on the
#        ENI, but egress still follows the SUBNET's route table, which has no
#        default route. The task cannot pull its image
#        (CannotPullContainerError), the deployment circuit breaker rolls back,
#        and the service never reaches steady state.
#     -> tasks therefore run in the PUBLIC subnets, whose route table has the
#        IGW default route (modules/vpc: aws_route_table.public), which is what
#        makes assign_public_ip actually work.
#
#   single_nat / ha_nat  ->  the private route tables do carry a NAT default
#        route, so tasks stay private and take no public IP.
#
# var.network_egress_mode also accepts "none" and "vpc_endpoints". Both leave
# assign_public_ip false, so tasks are placed private — correct for the posture
# each one names, but neither is usable today: "none" is by definition no
# egress, and this root instantiates no vpc_endpoints module (modules/
# vpc_endpoints exists but nothing calls it), so "vpc_endpoints" provisions no
# endpoints and behaves exactly like "none". Neither value is set by any
# profile or workflow. Wiring the endpoints module is tracked separately.
#
# This does NOT make a task port publicly reachable. The ECS security group
# (modules/vpc: aws_security_group.ecs, built from local.ecs_ingress_rules)
# admits 8000/8080 from the ALB security group only and has no CIDR ingress of
# any kind, so a public IP buys egress and nothing else. That invariant is
# asserted per profile in tests/profile_plan.tftest.hcl; do not weaken it while
# any profile places tasks in the public tier.
#
# Databases are unaffected — every data store stays in the isolated subnets.
# ---------------------------------------------------------------------------

locals {
  ecs_task_subnet_tier = local.assign_public_ip ? "public" : "private"
  ecs_task_subnets     = module.vpc.workload_subnets_by_tier[local.ecs_task_subnet_tier]
}

module "ecs" {
  source = "./modules/ecs"

  providers = {
    aws          = aws
    aws.untagged = aws.untagged
  }

  environment                      = var.environment
  project                          = var.project
  vpc_id                           = module.vpc.vpc_id
  task_subnets                     = local.ecs_task_subnets
  ecs_sg_id                        = module.vpc.ecs_sg_id
  ecr_backend_url                  = module.ecr.repository_urls["aether-backend"]
  backend_image_digest             = var.backend_image_digest
  ecr_ml_url                       = module.ecr.repository_urls["aether-ml-serving"]
  ml_image_digest                  = var.ml_image_digest
  alb_backend_tg_arn               = module.alb.backend_target_group_arn
  alb_ml_tg_arn                    = module.alb.ml_target_group_arn
  database_host                    = local.database_host
  database_port                    = local.database_port
  database_name                    = local.database_name
  kyber_app_url                    = var.kyber_app_url
  api_base_url                     = "https://${var.domain_name}"
  kyber_google_hosted_domain       = var.kyber_google_hosted_domain
  kyber_bootstrap_founder_email    = var.kyber_bootstrap_founder_email
  deployment_profile               = var.deployment_profile
  auth0_domain                     = var.auth0_domain
  auth0_api_audience               = var.auth0_api_audience
  auth0_mcp_audience               = var.enable_access_mcp_oauth ? "https://${var.domain_name}${var.access_mcp_path}" : ""
  enable_access_continuations      = var.enable_access_continuations
  enable_agent_deployment_registry = var.enable_agent_deployment_registry
  mcp_service_assertion_secret_arn = var.enable_access_mcp_oauth ? aws_secretsmanager_secret_version.access_mcp_service_assertion[0].arn : ""
  aether_app_url                   = local.aether_app_base_url
  # The pilot lane is staging-only and keeps the one-time first-admin route
  # armed behind its Secrets Manager token and durable single-use marker. The
  # approved operator address reuses the required alert recipient; no secret
  # value enters Terraform state or the task definition.
  first_admin_bootstrap_email = var.deployment_lane == "pilot" ? var.alert_email : ""
  # Internal staff who join the operator tenant as owner on a verified
  # sign-in. Pilot staging only; no other lane admits anyone by email.
  platform_operator_emails              = var.deployment_lane == "pilot" ? var.platform_operator_emails : []
  platform_operator_tenant_ids          = var.platform_operator_tenant_ids
  deployment_lane                       = var.deployment_lane
  identity_verification_secrets_enabled = var.identity_verification_secrets_enabled
  email_enabled                         = var.email_enabled
  self_signup_enabled                   = local.self_signup_enabled
  email_sender_domain                   = var.email_sender_domain
  lead_notification_email               = var.lead_notification_email
  stripe_billing_enabled                = var.deployment_lane == "pilot"
  stripe_annual_prices_enabled          = var.stripe_annual_prices_enabled
  feature_secrets_enabled               = var.feature_secrets_enabled
  stripe_checkout_success_url           = "${local.aether_app_base_url}/billing/success?session_id={CHECKOUT_SESSION_ID}"
  stripe_checkout_cancel_url            = "${local.aether_app_base_url}/billing/cancel"
  stripe_portal_return_url              = "${local.aether_app_base_url}/billing"

  # E3: Aurora Serverless v2 replaces RDS as the active database.
  # entrypoint.sh reads this ARN via DATABASE_URL_SECRET and builds DATABASE_URL.
  # The redis-auth-token key is omitted entirely when Redis is not provisioned —
  # an empty ARN would be handed to the execution role as a valueFrom.
  secret_arns = merge(
    module.secrets.secret_arns,
    local.enable_aurora ? { "db-password" = module.aurora[0].db_password_secret_arn } : {},
    local.redis_auth_secret_arn == "" ? {} : { "redis-auth-token" = local.redis_auth_secret_arn },
  )
  companion_secret_arns = module.secrets.companion_secret_arns
  secret_kms_key_arns = compact(concat(
    [module.secrets.kms_key_arn],
    local.enable_aurora && !var.aurora_express_mode ? [module.aurora[0].kms_key_arn] : [],
    local.enable_legacy_rds ? [module.rds[0].kms_key_arn] : [],
    local.enable_elasticache ? [module.elasticache[0].kms_key_arn] : [],
  ))

  # Which backend the task actually uses is stated explicitly rather than
  # inferred from whether a host string happens to be empty.
  event_broker      = local.event_broker
  cache_backend     = local.cache_backend
  graph_backend     = local.graph_backend
  analytics_backend = local.analytics_backend

  # The status page is a browser client of /health, so its production origin
  # must be present in the same canonical CORS list as the tenant application.
  # Operators can override the derived list for a non-canonical staging host.
  api_cors_origins = join(",", local.api_cors_origins)
  # Per-PR frontend previews: the backend allows exactly
  # https://pr-<N>.<this suffix> (services/api/shared/security/cors.py).
  cors_preview_origin_suffix = join("", local.frontend_preview_domains)

  # Resource gating, so IAM policies and alarms only cover what exists.
  enable_elasticache  = local.enable_elasticache
  enable_msk          = local.enable_msk
  enable_neptune      = local.enable_neptune
  enable_dedicated_ml = local.enable_dedicated_ml

  # No NAT on the cost-capped profiles: tasks take a public IP on the ENI.
  assign_public_ip = local.assign_public_ip

  # SNS→SQS fanout and the DynamoDB cache table are provisioned in every
  # profile; they are the lean backends and the scale rollback target.
  sqs_queue_url       = module.sqs.queue_url
  sqs_queue_arn       = module.sqs.queue_arn
  sqs_role_queue_urls = module.sqs.role_queue_urls
  sqs_role_queue_arns = module.sqs.role_queue_arns
  sns_topic_arn       = module.sqs.fanout_topic_arn

  # Dead-letter destinations. modules/sqs has always created these queues (they
  # are the redrive target of each role queue) but never published them, so no
  # task was ever told where to dead-letter. The runtime's old fallback was to
  # re-publish the poison message onto the queue it came from, where it was
  # re-received, matched no handler and was deleted — silent loss. That
  # fallback is gone and the runtime now raises, so these four inputs are what
  # keep dead-lettering working at all.
  sqs_dlq_url             = module.sqs.dlq_url
  sqs_dlq_arn             = module.sqs.dlq_arn
  sqs_role_dlq_queue_urls = module.sqs.role_dlq_queue_urls
  sqs_role_dlq_queue_arns = module.sqs.role_dlq_queue_arns

  # The non-api half of the schema-v2 runtime matrix: one entry per deployable
  # ECS SERVICE, keyed by the AETHER_ROLE token its task boots with. A
  # consolidated profile passes one `lean-worker` entry hosting eight roles; a
  # dedicated profile passes eight single-role entries.
  runtime_services = local.runtime_service_settings

  dynamodb_cache_table     = module.dynamodb_cache.table_name
  dynamodb_cache_table_arn = module.dynamodb_cache.table_arn

  # STORAGE_OBJECT_BUCKET for every backend task (section 10b).
  object_store_bucket     = aws_s3_bucket.object_store.bucket
  object_store_bucket_arn = aws_s3_bucket.object_store.arn
  # STORAGE_AUDIT_ARCHIVE_BUCKET: write-once audit ledger copy (section 10c).
  audit_archive_bucket     = aws_s3_bucket.audit_archive.bucket
  audit_archive_bucket_arn = aws_s3_bucket.audit_archive.arn

  # Normalized (section 4z) — "" whenever the profile omits the backend.
  kafka_bootstrap_servers = local.kafka_bootstrap_servers
  redis_host              = local.redis_host
  redis_port              = local.redis_port
  neptune_endpoint        = local.neptune_endpoint

  # ML_SERVING_URL: set to ALB DNS once DNS/cert is in place; empty = backend uses "not_trained" fallback
  ml_serving_url = ""

  # E2: ML predict routes run in-process inside aether-app on any profile that
  # does not provision the dedicated service. Advisory only — resource creation
  # is driven by enable_dedicated_ml above.
  ml_serving_inline = !local.enable_dedicated_ml

  # Provider-credential envelope-encryption CMK id → CREDENTIAL_KMS_KEY_ID.
  # Empty when the CMK is disabled (tftest apply run passes enable_credential_kms
  # = false); module/ecs already skips injecting the env var for an empty id.
  credential_kms_key_id = try(module.kms_credentials[0].key_id, "")

  # The api service, straight from the runtime matrix (profiles.tf). There is
  # no ecs_backend_* variable to disagree with it any more, and no
  # use_fargate_spot flag: the matrix pins api to on-demand at every capacity,
  # which is what the previous `use_fargate_spot = true` was quietly violating.
  backend_cpu               = local.api_cpu
  backend_memory            = local.api_memory
  backend_desired_count     = local.api_desired_count
  backend_min_capacity      = local.api_min_capacity
  backend_max_capacity      = local.api_max_capacity
  backend_capacity_provider = local.api_capacity_provider

  # ML serving is not described by the runtime matrix (it is a service, not a
  # runtime role), so it keeps its own variables.
  ml_cpu          = var.ecs_ml_cpu
  ml_memory       = var.ecs_ml_memory
  ml_min_capacity = var.ecs_ml_min_capacity
  ml_max_capacity = var.ecs_ml_max_capacity

  log_retention_days = var.log_retention_days
}

# ---------------------------------------------------------------------------
# 6b. Customer-facing Access Kit MCP (opt-in, isolated task identity)
#
# This service shares only the existing ECS cluster and ALB. It has a dedicated
# task definition, task/execution roles, security group, log group and target
# group; it receives no application secret and its task role has no AWS policy.
# The ECR repository is provisioned separately so an immutable image can be
# published before the service is enabled.
# ---------------------------------------------------------------------------

module "access_mcp" {
  source = "./modules/access_mcp"
  count  = var.enable_access_mcp ? 1 : 0

  # The ECS service may only attach after the ALB has associated this target
  # group with its HTTPS listener rule.
  depends_on = [module.alb]

  environment                   = var.environment
  project                       = var.project
  aws_region                    = var.aws_region
  vpc_id                        = module.vpc.vpc_id
  subnet_ids                    = values(local.ecs_task_subnets)
  assign_public_ip              = local.assign_public_ip
  alb_sg_id                     = module.vpc.alb_sg_id
  cluster_arn                   = module.ecs.cluster_arn
  target_group_arn              = module.alb.access_mcp_target_group_arn
  ecr_repository_url            = try(module.ecr.repository_urls["aether-access-mcp"], "")
  ecr_repository_arn            = try(module.ecr.repository_arns["aether-access-mcp"], "")
  image_digest                  = var.access_mcp_image_digest
  api_url                       = "https://${var.domain_name}"
  allowed_host                  = var.domain_name
  allowed_origins               = var.access_mcp_allowed_origins
  access_mcp_path               = var.access_mcp_path
  oauth_resource_uri            = var.enable_access_mcp_oauth ? "https://${var.domain_name}${var.access_mcp_path}" : ""
  oauth_issuer                  = var.enable_access_mcp_oauth ? "https://${var.auth0_domain}/" : ""
  service_assertion_secret_arn  = var.enable_access_mcp_oauth ? aws_secretsmanager_secret_version.access_mcp_service_assertion[0].arn : ""
  service_assertion_kms_key_arn = module.secrets.kms_key_arn
  log_retention_days            = var.log_retention_days
  desired_count                 = local.access_mcp_desired_count
}

# ---------------------------------------------------------------------------
# 6a. Provider-credential CMK — task-role crypto grant
#
# The task role may only call the four envelope-crypto actions
# (Encrypt/Decrypt/GenerateDataKey/DescribeKey) on the credential CMK, under
# exactly the five-key {tenant_id, provider, environment, slot_name,
# credential_version} encryption context — the condition lives in the attached
# policy JSON itself via kms:EncryptionContextKeys. aws_iam_role_policy.role
# takes the role NAME, hence module.ecs.task_role_name. The resource is
# count-gated on var.enable_credential_kms (default true) so a deployment that
# disables the CMK — today only the tftest apply run, whose throwaway apply
# cannot tear down a prevent_destroy resource — creates no dangling grant.
# ---------------------------------------------------------------------------

resource "aws_iam_role_policy" "credential_kms" {
  count  = var.enable_credential_kms ? 1 : 0
  name   = "${var.project}-${var.environment}-credential-kms"
  role   = module.ecs.task_role_name
  policy = module.kms_credentials[0].iam_policy_json
}

# ---------------------------------------------------------------------------
# 7. Monitoring
# ---------------------------------------------------------------------------

module "monitoring" {
  source = "./modules/monitoring"

  environment          = var.environment
  project              = var.project
  ecs_cluster_name     = module.ecs.cluster_name
  backend_service_name = module.ecs.backend_service_name
  ml_service_name      = module.ecs.ml_service_name
  # E3: Aurora is now the active database — pass cluster_identifier so
  # the monitoring module enables the Aurora ACU alarm and dashboard widget.
  # aurora_max_acu follows the profile so the max-ACU alarm threshold tracks
  # the capacity the cluster was actually given.
  aurora_cluster_id           = local.enable_aurora ? module.aurora[0].cluster_identifier : ""
  aurora_max_acu              = var.aurora_max_acu
  enable_aurora_observability = local.enable_aurora
  alb_arn_suffix              = module.alb.alb_arn_suffix

  # Alarm gating: a profile that provisions no Redis/Kafka/Neptune/dedicated ML
  # must not create alarms whose dimensions point at nothing — they would sit
  # permanently in INSUFFICIENT_DATA and mask real alerts.
  enable_elasticache  = local.enable_elasticache
  enable_msk          = local.enable_msk
  enable_neptune      = local.enable_neptune
  enable_dedicated_ml = local.enable_dedicated_ml

  # Dimensions for the gated stores' alarms — "" whenever the store is absent.
  elasticache_replication_group_id = local.elasticache_replication_group_id
  msk_cluster_name                 = local.msk_cluster_name
  neptune_cluster_id               = local.neptune_cluster_id

  # Alarms for the LEAN REPLACEMENT services. These are required, not optional:
  # a profile that swaps Redis for DynamoDB and Kafka for SQS and then ships no
  # alarms for DynamoDB or SQS has removed its own observability, which is the
  # failure mode the cost policy is most likely to cause.
  dynamodb_cache_table_name           = module.dynamodb_cache.table_name
  enable_dynamodb_cache_observability = local.enable_dynamodb_cache
  sqs_queue_name                      = local.sqs_queue_name
  sqs_dlq_name                        = local.sqs_dlq_name

  # A permanently-failed role inside a still-running consolidated task keeps
  # the ECS service at steady state, so the orchestrator never replaces it.
  # modules/monitoring turns the supervisor's log line into a metric and an
  # alarm; without these group names there is no alarm to raise.
  runtime_service_log_groups = module.ecs.runtime_service_log_groups

  alert_email        = var.alert_email
  log_retention_days = var.log_retention_days
}

# ---------------------------------------------------------------------------
# 8. ML Drift Lambda (nightly PSI check → Aether/MLDrift CloudWatch namespace)
# Depends on monitoring so the log_archive_bucket name is available.
# ---------------------------------------------------------------------------

module "ml_drift_lambda" {
  source = "./modules/ml_drift_lambda"

  environment = var.environment
  project     = var.project
  log_bucket  = module.monitoring.log_archive_bucket
  # Off while staging is asleep (multiplier 0); always on for profiles without
  # a staging_state block (multiplier 1).
  enabled = local.staging_state_multiplier > 0
}

# ---------------------------------------------------------------------------
# 9. Auth0 (SPA + native CLI clients and API resource server)
# ---------------------------------------------------------------------------

# The Auth0 MANAGEMENT credentials are deliberately absent from this call, and
# from variables.tf. `terraform show -json` emits every root variable verbatim
# — `sensitive = true` does not redact the plan JSON's top-level `variables`
# object — so a credential held as a Terraform variable is a credential in
# every plan artifact. The provider reads AUTH0_DOMAIN, AUTH0_CLIENT_ID and
# AUTH0_CLIENT_SECRET from the runner's environment instead; see
# modules/auth0/main.tf. The non-secret tenant domain is used only to configure
# the hosted Aether SPA.
module "auth0" {
  source = "./modules/auth0"

  environment      = var.environment
  api_audience     = var.auth0_api_audience
  mcp_resource_uri = var.enable_access_mcp_oauth ? "https://${var.domain_name}${var.access_mcp_path}" : ""
  # Self-registration for MCP hosts (DCR / CIMD), read-only by default grant.
  enable_mcp_client_registration = var.enable_access_mcp_dcr

  # Per-PR previews (pr-<N>.<preview app domain>) sign in against the same
  # staging Auth0 application; Auth0 accepts a leading subdomain wildcard.
  # The product's own URL (aether.<domain>/app on staging) plus
  # var.aether_app_url, which on staging is the app host that now redirects
  # to it (kept while sessions and bookmarks move over).
  aether_callback_urls = concat(distinct(["${local.aether_app_base_url}/callback", "${var.aether_app_url}/callback"]), [for d in local.frontend_preview_domains : "https://*.${d}/callback"])
  aether_logout_urls   = concat(distinct(["${local.aether_app_base_url}/login", local.aether_app_base_url, "${var.aether_app_url}/login", var.aether_app_url]), [for d in local.frontend_preview_domains : "https://*.${d}"])
  aether_web_origins   = concat(distinct([local.aether_app_origin, var.aether_app_url]), [for d in local.frontend_preview_domains : "https://*.${d}"])

  kyber_callback_urls = ["${var.kyber_app_url}/callback"]
  kyber_logout_urls   = [var.kyber_app_url]
  kyber_web_origins   = [var.kyber_app_url]
  # The pilot lane deliberately defers Google/GCP and every other external
  # social-provider credential. Do not let the module default turn those
  # optional connections back on with empty credentials; that would make a
  # lean staging plan depend on providers that are explicitly out of scope.
  enable_social_connections = local.auth0_social_enabled
  social_providers          = local.auth0_social_providers
  google_client_id          = var.auth0_google_client_id
  google_client_secret      = var.auth0_google_client_secret
  apple_client_id           = var.auth0_apple_client_id
  apple_client_secret       = var.auth0_apple_client_secret
  apple_team_id             = var.auth0_apple_team_id
  apple_key_id              = var.auth0_apple_key_id
  # Kyber identity is deferred in the pilot: its Google association holds only
  # the Aether clients there.
  social_kyber_enabled = var.deployment_lane != "pilot"
}

locals {
  # A social provider is created only when its credentials are provisioned.
  # In the pilot lane that is the only way one turns on (no connection is
  # ever created with empty credentials); the full lane keeps honoring
  # enable_social_connections for every provider.
  auth0_provisioned_social = compact([
    var.auth0_google_client_id != "" && var.auth0_google_client_secret != "" ? "google" : "",
    alltrue([for v in [var.auth0_apple_client_id, var.auth0_apple_client_secret, var.auth0_apple_team_id, var.auth0_apple_key_id] : v != ""]) ? "apple" : "",
  ])
  auth0_social_providers = var.deployment_lane == "pilot" ? local.auth0_provisioned_social : (
    var.enable_social_connections ? ["google", "apple", "twitter", "microsoft", "slack"] : local.auth0_provisioned_social
  )
  auth0_social_enabled = length(local.auth0_social_providers) > 0
}

# Release the two legacy full-set Auth0 resources without deleting any remote
# client associations. The singular Aether association resource now appends
# only Aether's database-connection access; all other existing associations
# remain untouched by the pilot plan.
removed {
  from = module.auth0.auth0_connection_clients.aether_db

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.auth0.auth0_connection_clients.kyber_db

  lifecycle {
    destroy = false
  }
}

# ---------------------------------------------------------------------------
# 10. Static SPA origins + SSM parameters
# Private S3 origins for the immutable SPA bundles. The deploy workflow
# resolves the bucket names from /aether/<env>/AETHER_STATIC_BUCKET and
# /aether/<env>/KYBER_STATIC_BUCKET before publishing.
# ---------------------------------------------------------------------------

locals {
  public_amplify_origins = var.amplify_custom_domain_enabled && var.amplify_domain_name != "" ? [
    "https://www.${var.amplify_domain_name}",
    "https://aether.${var.amplify_domain_name}",
    "https://docs.${var.amplify_domain_name}",
    "https://app.${var.amplify_domain_name}",
    "https://status.${var.amplify_domain_name}",
  ] : []
  api_cors_origins = distinct(compact(concat(
    var.api_cors_origins,
    [var.aether_app_url, var.kyber_app_url],
    local.public_amplify_origins,
  )))

  # Required in every deployable profile (config/runtime_deployment.yaml sets
  # static_frontends: true for all four). Gated anyway so the required-resource
  # side of the cost policy is enforced by the same mechanism as the forbidden
  # side, and an empty map is a visible, testable failure.
  static_frontends = local.enable_static_frontends ? {
    aether = "AETHER_STATIC_BUCKET"
    kyber  = "KYBER_STATIC_BUCKET"
  } : {}
}

resource "aws_s3_bucket" "static_frontend" {
  for_each = local.static_frontends
  bucket   = lower("${var.project}-${var.environment}-${each.key}-static")

  tags = {
    Name    = lower("${var.project}-${var.environment}-${each.key}-static")
    Purpose = "immutable-static-spa-origin-${each.key}"
  }
}

resource "aws_s3_bucket_public_access_block" "static_frontend" {
  for_each                = local.static_frontends
  bucket                  = aws_s3_bucket.static_frontend[each.key].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "static_frontend" {
  for_each = local.static_frontends
  bucket   = aws_s3_bucket.static_frontend[each.key].id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_ssm_parameter" "static_frontend_bucket" {
  for_each = local.static_frontends
  name     = "/aether/${var.environment}/${each.value}"
  type     = "String"
  value    = aws_s3_bucket.static_frontend[each.key].bucket

  tags = {
    Purpose = "Static SPA origin bucket name consumed by the deploy workflow"
  }
}

# ---------------------------------------------------------------------------
# 10b. API object store (STORAGE_OBJECT_BUCKET)
# The backend's object store: the erasure journal (erasure-journal/), which
# must outlive a database restore (docs/operations/BACKUP-RESTORE.md), plus
# data-exchange files and report exports. Private, encrypted, TLS only and
# versioned so an overwrite or delete can be recovered. A delete leaves a
# non-current version behind; those expire after 30 days so an erased object
# is gone from the bucket within that window.
# ---------------------------------------------------------------------------

resource "aws_s3_bucket" "object_store" {
  bucket = lower("${var.project}-${var.environment}-object-store")

  tags = {
    Name    = lower("${var.project}-${var.environment}-object-store")
    Purpose = "api-object-store-erasure-journal-and-exports"
  }
}

resource "aws_s3_bucket_public_access_block" "object_store" {
  bucket                  = aws_s3_bucket.object_store.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "object_store" {
  bucket = aws_s3_bucket.object_store.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_versioning" "object_store" {
  bucket = aws_s3_bucket.object_store.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "object_store" {
  bucket = aws_s3_bucket.object_store.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "object_store" {
  bucket = aws_s3_bucket.object_store.id

  rule {
    id     = "expire-noncurrent-versions"
    status = "Enabled"
    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    expiration {
      expired_object_delete_marker = true
    }
  }

  rule {
    id     = "abort-incomplete-multipart"
    status = "Enabled"
    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  depends_on = [aws_s3_bucket_versioning.object_store]
}

resource "aws_s3_bucket_policy" "object_store" {
  bucket = aws_s3_bucket.object_store.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.object_store.arn, "${aws_s3_bucket.object_store.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.object_store]
}

# ---------------------------------------------------------------------------
# 10c. Audit archive (STORAGE_AUDIT_ARCHIVE_BUCKET)
# The write-once copy of the security audit ledger
# (services/api/governance/security/audit_archive.py). Object lock is on by
# default for the audit retention period, so a segment cannot be changed or
# removed before then (var.audit_archive_lock_mode says by whom, if anyone).
# The task role may write and read here but not delete. Once a segment's lock
# ends it is expired, so the bucket does not grow without limit.
# ---------------------------------------------------------------------------

resource "aws_s3_bucket" "audit_archive" {
  bucket              = lower("${var.project}-${var.environment}-audit-archive")
  object_lock_enabled = true

  tags = {
    Name    = lower("${var.project}-${var.environment}-audit-archive")
    Purpose = "write-once-security-audit-ledger-copy"
  }
}

resource "aws_s3_bucket_public_access_block" "audit_archive" {
  bucket                  = aws_s3_bucket.audit_archive.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "audit_archive" {
  bucket = aws_s3_bucket.audit_archive.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_versioning" "audit_archive" {
  bucket = aws_s3_bucket.audit_archive.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_object_lock_configuration" "audit_archive" {
  bucket = aws_s3_bucket.audit_archive.id

  rule {
    default_retention {
      mode = var.audit_archive_lock_mode
      days = var.audit_archive_retention_days
    }
  }

  depends_on = [aws_s3_bucket_versioning.audit_archive]
}

resource "aws_s3_bucket_server_side_encryption_configuration" "audit_archive" {
  bucket = aws_s3_bucket.audit_archive.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "audit_archive" {
  bucket = aws_s3_bucket.audit_archive.id

  rule {
    id     = "expire-after-retention"
    status = "Enabled"
    filter {}

    expiration {
      days = var.audit_archive_retention_days + 1
    }

    noncurrent_version_expiration {
      noncurrent_days = 1
    }
  }

  rule {
    id     = "abort-incomplete-multipart"
    status = "Enabled"
    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  depends_on = [aws_s3_bucket_versioning.audit_archive]
}

resource "aws_s3_bucket_policy" "audit_archive" {
  bucket = aws_s3_bucket.audit_archive.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.audit_archive.arn, "${aws_s3_bucket.audit_archive.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
      {
        # Object lock keeps old versions but still lets anyone who may write
        # put a new current version over a segment, which is what verify
        # reads. Writes must be conditional creates, for every principal.
        Sid       = "DenyOverwritingPuts"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.audit_archive.arn}/*"
        Condition = { Null = { "s3:if-none-match" = "true" } }
      },
      {
        # A delete without a version adds a delete marker, after which a
        # conditional create would succeed under the segment's key.
        Sid       = "DenyDeleteMarkers"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:DeleteObject"
        Resource  = "${aws_s3_bucket.audit_archive.arn}/*"
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.audit_archive]
}

# ---------------------------------------------------------------------------
# 11. AWS Amplify Hosting — product frontend surfaces
# Each app builds from the monorepo root with an app-specific appRoot in
# amplify.yml. Custom domains use the canonical olympuslabsml.com family.
# Squarespace remains the registrar/DNS and apex redirect surface; Amplify
# hosts the canonical Olympus, Aether, docs, app, and status applications.
# Gated by the same enable_static_frontends toggle used for S3 origins.
# ---------------------------------------------------------------------------

locals {
  # Staging's Aether host serves the unified site (apps/public-site). Other
  # environments keep the prerendered aether-marketing build until the site
  # prerenders its own per-route metadata, sitemap and robots file.
  aether_host_serves_site = var.environment == "staging"
  # provider=connection pairs for the product's social sign-in buttons. The key
  # is absent when social connections are off, so the SPA renders no buttons.
  aether_social_login_env = length(module.auth0.aether_social_connections) > 0 ? {
    VITE_AUTH0_SOCIAL_CONNECTIONS = join(",", [for provider, connection in module.auth0.aether_social_connections : "${provider}=${connection}"])
  } : {}
  # Unset keeps the backend's own default (invitation-only on staging, self
  # sign-up elsewhere), written explicitly into the task definitions.
  self_signup_enabled = var.self_signup_enabled != null ? var.self_signup_enabled : var.environment != "staging"

  # Hosts the site app answers for. On staging it also takes over www (the
  # Olympus pages), docs and status, and the old apps that served them are
  # retired (removed from amplify_apps, so Terraform deletes them). Elsewhere
  # the site serves only the aether host and every app keeps its own host.
  site_host_prefixes   = local.aether_host_serves_site ? ["aether", "www", "docs", "status", "app"] : ["aether"]
  site_host_owner_apps = local.aether_host_serves_site ? ["olympus-marketing", "docs", "status", "aether-app"] : []

  # One app per environment: on staging the site app also serves the product
  # under /app (built by the apps/public-site entry in amplify.yml), so the
  # product's public URL is aether.<domain>/app and the app host redirects
  # there. Elsewhere the product keeps its own app and var.aether_app_url.
  product_under_site = local.aether_host_serves_site && var.amplify_custom_domain_enabled && var.amplify_domain_name != ""
  aether_app_base_url = (
    local.product_under_site ? "https://aether.${var.amplify_domain_name}/app" : var.aether_app_url
  )
  aether_app_origin = (
    local.product_under_site ? "https://aether.${var.amplify_domain_name}" : var.aether_app_url
  )

  amplify_apps = {
    for key, app in local.amplify_app_catalog : key => app
    if !contains(local.site_host_owner_apps, key)
  }

  amplify_app_catalog = local.enable_static_frontends ? {
    olympus-marketing = {
      name        = "${var.project}-${var.environment}-olympus-marketing"
      app_root    = "apps/marketing-olympus"
      description = "Olympus Labs corporate marketing site"
      subdomain   = "www"
    }
    # On staging, the unified Olympus + Aether site (apps/public-site), which
    # keeps this app's key and name.
    aether-marketing = {
      name        = local.aether_host_serves_site ? "${var.project}-${var.environment}-web" : "${var.project}-${var.environment}-aether-marketing"
      app_root    = local.aether_host_serves_site ? "apps/public-site" : "apps/marketing-aether"
      description = local.aether_host_serves_site ? "Unified Olympus Labs and Aether site" : "Aether product marketing site"
      subdomain   = "aether"
    }
    docs = {
      name        = "${var.project}-${var.environment}-docs"
      app_root    = "apps/docs"
      description = "Aether developer documentation portal"
      subdomain   = "docs"
    }
    aether-app = {
      name        = "${var.project}-${var.environment}-aether-app"
      app_root    = "apps/aether-web"
      description = "Aether customer application dashboard"
      subdomain   = "app"
    }
    status = {
      name        = "${var.project}-${var.environment}-status"
      app_root    = "apps/status"
      description = "Aether public service status page"
      subdomain   = "status"
    }
  } : {}

  # Marketing routes are prerendered and must be served as files. The two
  # client-routed applications need an index fallback, while the Aether
  # marketing auth threshold gets only the three explicit hand-off routes.
  # Keeping these rules per-app prevents a blanket rewrite from replacing
  # prerendered marketing shells and their route-specific metadata.
  #
  # The index fallback must be "404-200" (serve index.html only when no file
  # exists at the path). A plain "200" rewrite of "/<*>" also captures
  # /assets/*.js and *.css, so the browser receives HTML for its bundles and
  # the application renders blank.
  # AWS's documented single-page-app rewrite source: paths without a file
  # extension, or whose extension is not a static asset.
  spa_route_pattern = "</^[^.]+$|\\.(?!(css|gif|ico|jpg|jpeg|js|png|txt|svg|woff|woff2|ttf|map|json|webp|xml|webmanifest)$)([^.]+$)/>"
  # The product's page routes under /app (no file extension); its bundles and
  # assets under /app/ are served as files.
  app_route_pattern = "</^\\/app\\/[^.]*$/>"

  amplify_custom_rules = {
    "aether-app" = [
      { source = "/<*>", target = "/index.html", status = "404-200" },
    ]
    docs = [
      { source = "/<*>", target = "/index.html", status = "404-200" },
    ]
    # Unified site: it also serves the product (Auth0 sign-in and sign-up,
    # keeping the pricing page's ?plan=) under /app from this app: /app/* page routes are rewritten to the
    # product's index.html (its bundles under /app/assets stay files), and the
    # legacy marketing auth paths go to the product's /login and /signup. The docs and status hosts are sent to /docs and /status by the
    # site itself (Amplify does not apply host-based rules with paths).
    # Every other page route is rewritten to index.html with a 200: the regex
    # matches paths with no file extension, or an extension that is not a
    # static asset, so bundles, images and fonts are still served as files and
    # routes are neither 404s nor redirected to a trailing slash.
    # The prerendered aether-marketing build keeps its auth-threshold rewrites.
    "aether-marketing" = local.aether_host_serves_site ? [
      { source = "/app/signin", target = "/app/login", status = "302" },
      { source = "/app", target = "/app/", status = "302" },
      { source = local.app_route_pattern, target = "/app/index.html", status = "200" },
      { source = "/login", target = "/app/login", status = "302" },
      { source = "/signup", target = "/app/signup", status = "302" },
      { source = "/forgot-password", target = "/app/login", status = "302" },
      { source = local.spa_route_pattern, target = "/index.html", status = "200" },
      ] : [
      { source = "/login", target = "/index.html", status = "200" },
      { source = "/signup", target = "/index.html", status = "200" },
      { source = "/forgot-password", target = "/index.html", status = "200" },
    ]
  }
}

# ---------------------------------------------------------------------------
# Per-PR frontend previews (staging only)
# ---------------------------------------------------------------------------
# One Amplify app with no repository connection: frontend-preview.yml builds
# the Aether app for a same-repository pull request and deploys it to branch
# pr-<N> (https://pr-<N>.<default_domain>), and deletes that branch when the
# pull request closes or merges. Previews call the staging API and staging
# Auth0; they hold no data of their own.
locals {
  # Work is promoted Development -> staging -> main. The staging profile's web
  # apps therefore build from `staging`; production web (which is bound by
  # amplify-status-production.yml, not by this module) builds from `main`.
  amplify_branch = var.amplify_branch != "" ? var.amplify_branch : (var.environment == "staging" ? "staging" : "main")
}

locals {
  enable_frontend_previews = var.enable_frontend_previews && local.enable_static_frontends && var.environment == "staging"
  frontend_preview_domains = [for app in aws_amplify_app.frontend_preview : app.default_domain]
}

resource "aws_amplify_app" "frontend_preview" {
  count = local.enable_frontend_previews ? 1 : 0

  name        = "${var.project}-development-web"
  description = "Development web app: per-PR previews of the Aether app (branches pr-<N>, managed by frontend-preview.yml)"
  platform    = "WEB"

  # The same single-page-app rewrite the other client-routed apps use. A bare
  # "/<*>" 404-200 rule does not apply to branches uploaded by deployment: a
  # deep link such as /callback (the Auth0 redirect) was answered with a 301 to
  # /callback/ and then a 404, so sign-in could not complete on a preview.
  custom_rule {
    source = local.spa_route_pattern
    target = "/index.html"
    status = "200"
  }

  tags = {
    Name        = "${var.project}-development-web"
    Purpose     = "Per-PR frontend previews"
    Environment = var.environment
  }
}

resource "aws_amplify_app" "frontend" {
  for_each = local.amplify_apps

  name       = each.value.name
  repository = var.amplify_github_repository

  # AWS Amplify CreateApp requires a repository token for both public and
  # private GitHub repositories. The hosted workflow fails closed before AWS
  # credentials are assumed when this value is absent or a placeholder.
  access_token = var.amplify_github_access_token

  build_spec = <<-YAML
    version: 1
    applications:
      - appRoot: ${each.value.app_root}
        frontend:
          buildPath: /
          phases:
            preBuild:
              commands:
                - npm ci
            build:
              commands:
                - npm run build --workspace=${each.value.app_root}
          artifacts:
            baseDirectory: ${each.value.app_root}/dist
            files:
              - '**/*'
          cache:
            paths:
              - node_modules/**/*
  YAML

  environment_variables = merge(
    {
      AETHER_ENV = var.environment
      _LIVE_UPDATES = jsonencode([
        { pkg = "node", type = "nvm", version = "20" }
      ])
    },
    each.key == "aether-app" ? merge(local.aether_social_login_env, {
      VITE_AETHER_ENV         = var.environment
      VITE_API_BASE_URL       = "https://${var.domain_name}"
      VITE_AETHER_ENDPOINT    = "https://${var.domain_name}"
      VITE_AUTH0_DOMAIN       = var.auth0_domain
      VITE_AUTH0_CLIENT_ID    = module.auth0.aether_client_id
      VITE_AUTH0_AUDIENCE     = var.auth0_api_audience
      VITE_AUTH0_REDIRECT_URI = "${var.aether_app_url}/callback"
      VITE_AUTH0_LOGOUT_URI   = "${var.aether_app_url}/login"
    }) : {},
    each.key == "aether-marketing" && local.aether_host_serves_site ? merge(local.aether_social_login_env, {
      # Public build settings for the unified site. Prices are published on
      # staging and production alike (owner decision).
      VITE_API_BASE_URL   = "https://${var.domain_name}"
      VITE_STATUS_API_URL = var.status_api_url
      # 90-day per-component uptime for the status page's bars.
      VITE_STATUS_HISTORY_URL = "https://${var.domain_name}/v1/status/history"
      VITE_PUBLISH_PRICES     = "true"
      VITE_SITE_AETHER_URL    = "https://aether.${var.amplify_domain_name}"
      VITE_SITE_OLYMPUS_URL   = "https://www.${var.amplify_domain_name}"
      # The product, built under /app by the same app (amplify.yml).
      VITE_AETHER_ENV         = var.environment
      VITE_AETHER_ENDPOINT    = "https://${var.domain_name}"
      VITE_AUTH0_DOMAIN       = var.auth0_domain
      VITE_AUTH0_CLIENT_ID    = module.auth0.aether_client_id
      VITE_AUTH0_AUDIENCE     = var.auth0_api_audience
      VITE_AUTH0_REDIRECT_URI = "${local.aether_app_base_url}/callback"
      VITE_AUTH0_LOGOUT_URI   = "${local.aether_app_base_url}/login"
    }) : {},
    each.key == "status" ? {
      VITE_STATUS_API_URL              = var.status_api_url
      VITE_STATUS_DOCS_URL             = "https://docs.${var.amplify_domain_name}"
      VITE_STATUS_AETHER_MARKETING_URL = "https://aether.${var.amplify_domain_name}"
    } : {},
  )

  platform = "WEB"

  dynamic "custom_rule" {
    for_each = lookup(local.amplify_custom_rules, each.key, [])
    content {
      source = custom_rule.value.source
      target = custom_rule.value.target
      status = custom_rule.value.status
    }
  }

  tags = {
    Name        = each.value.name
    Purpose     = each.value.description
    Environment = var.environment
  }
}

resource "aws_amplify_branch" "main" {
  for_each = local.amplify_apps

  app_id      = aws_amplify_app.frontend[each.key].id
  branch_name = local.amplify_branch

  framework = "React"
  stage     = var.environment == "production" ? "PRODUCTION" : "DEVELOPMENT"

  environment_variables = merge(
    {
      AETHER_ENV = var.environment
    },
    each.key == "aether-app" ? merge(local.aether_social_login_env, {
      VITE_AETHER_ENV         = var.environment
      VITE_API_BASE_URL       = "https://${var.domain_name}"
      VITE_AETHER_ENDPOINT    = "https://${var.domain_name}"
      VITE_AUTH0_DOMAIN       = var.auth0_domain
      VITE_AUTH0_CLIENT_ID    = module.auth0.aether_client_id
      VITE_AUTH0_AUDIENCE     = var.auth0_api_audience
      VITE_AUTH0_REDIRECT_URI = "${var.aether_app_url}/callback"
      VITE_AUTH0_LOGOUT_URI   = "${var.aether_app_url}/login"
    }) : {},
    each.key == "aether-marketing" && local.aether_host_serves_site ? merge(local.aether_social_login_env, {
      # Public build settings for the unified site. Prices are published on
      # staging and production alike (owner decision).
      VITE_API_BASE_URL       = "https://${var.domain_name}"
      VITE_STATUS_API_URL     = var.status_api_url
      VITE_STATUS_HISTORY_URL = "https://${var.domain_name}/v1/status/history"
      VITE_PUBLISH_PRICES     = "true"
      VITE_SITE_AETHER_URL    = "https://aether.${var.amplify_domain_name}"
      VITE_SITE_OLYMPUS_URL   = "https://www.${var.amplify_domain_name}"
      # The product, built under /app by the same app (amplify.yml).
      VITE_AETHER_ENV         = var.environment
      VITE_AETHER_ENDPOINT    = "https://${var.domain_name}"
      VITE_AUTH0_DOMAIN       = var.auth0_domain
      VITE_AUTH0_CLIENT_ID    = module.auth0.aether_client_id
      VITE_AUTH0_AUDIENCE     = var.auth0_api_audience
      VITE_AUTH0_REDIRECT_URI = "${local.aether_app_base_url}/callback"
      VITE_AUTH0_LOGOUT_URI   = "${local.aether_app_base_url}/login"
    }) : {},
    each.key == "status" ? {
      VITE_STATUS_API_URL = var.status_api_url
      VITE_STATUS_DOCS_URL = (
        var.amplify_custom_domain_enabled && var.amplify_domain_name != ""
        ? "https://docs.${var.amplify_domain_name}"
        : "https://${aws_amplify_app.frontend["docs"].default_domain}"
      )
      VITE_STATUS_AETHER_MARKETING_URL = (
        var.amplify_custom_domain_enabled && var.amplify_domain_name != ""
        ? "https://aether.${var.amplify_domain_name}"
        : "https://${aws_amplify_app.frontend["aether-marketing"].default_domain}"
      )
    } : {}
  )

  tags = {
    Name        = "${each.value.name}-${local.amplify_branch}"
    Environment = var.environment
  }
}

resource "aws_amplify_domain_association" "frontend" {
  # The site app has its own association (below); apps whose host moved to it
  # hold none.
  for_each = {
    for k, v in local.amplify_apps : k => v
    if var.amplify_custom_domain_enabled && var.amplify_domain_name != ""
    && k != "aether-marketing" && !contains(local.site_host_owner_apps, k)
  }

  app_id      = aws_amplify_app.frontend[each.key].id
  domain_name = var.amplify_domain_name

  sub_domain {
    branch_name = aws_amplify_branch.main[each.key].branch_name
    prefix      = each.value.subdomain
  }
}

# The site app's association, with every host it serves. It depends on the
# other associations so that, when a host moves to the site, Terraform removes
# the old app's association before this one claims the host (Amplify maps each
# host to one app).
resource "aws_amplify_domain_association" "site" {
  count = (
    contains(keys(local.amplify_apps), "aether-marketing")
    && var.amplify_custom_domain_enabled && var.amplify_domain_name != ""
  ) ? 1 : 0

  app_id      = aws_amplify_app.frontend["aether-marketing"].id
  domain_name = var.amplify_domain_name

  dynamic "sub_domain" {
    for_each = toset(local.site_host_prefixes)
    content {
      branch_name = aws_amplify_branch.main["aether-marketing"].branch_name
      prefix      = sub_domain.value
    }
  }

  # A newly added host verifies only after its Route 53 record (which reads
  # this association) points at the site, so do not block the apply on it.
  # The lifecycle preflight checks every host's mapping before the next wake.
  wait_for_verification = false

  depends_on = [aws_amplify_domain_association.frontend]
}

moved {
  from = aws_amplify_domain_association.frontend["aether-marketing"]
  to   = aws_amplify_domain_association.site[0]
}

resource "aws_ssm_parameter" "amplify_app_id" {
  for_each = local.amplify_apps
  name     = "/aether/${var.environment}/amplify/${each.key}/app-id"
  type     = "String"
  value    = aws_amplify_app.frontend[each.key].id

  tags = {
    Purpose = "Amplify app ID for ${each.value.description}"
  }
}

resource "aws_ssm_parameter" "amplify_default_domain" {
  for_each = local.amplify_apps
  name     = "/aether/${var.environment}/amplify/${each.key}/default-domain"
  type     = "String"
  value    = aws_amplify_app.frontend[each.key].default_domain

  tags = {
    Purpose = "Amplify default domain for ${each.value.description}"
  }
}

# ---------------------------------------------------------------------------
# 12. Squarespace DNS — apex redirect and product subdomains
# Squarespace remains the registrar/DNS provider and owns the apex redirect
# surface. Amplify owns the canonical Olympus, Aether, docs, app, and status
# applications; Kyber has no public DNS record unless explicitly enabled for
# an internal routing target.
# Requires a Route 53 hosted zone for the production domain.
# ---------------------------------------------------------------------------

resource "aws_route53_zone" "production" {
  count = var.squarespace_hosted_zone_enabled ? 1 : 0
  name  = var.amplify_domain_name

  lifecycle {
    # One DNS mode per profile: a delegated zone supplied through
    # product_dns_zone_id must never be silently ignored in favor of this one.
    precondition {
      condition     = var.product_dns_zone_id == ""
      error_message = "squarespace_hosted_zone_enabled and product_dns_zone_id are mutually exclusive; choose one DNS mode."
    }
  }

  tags = {
    Name        = "${var.project}-${var.environment}-production-zone"
    Purpose     = "Production DNS for ${var.amplify_domain_name}"
    Environment = var.environment
  }
}

locals {
  # Product DNS lives in a Route 53 zone for amplify_domain_name: either the
  # Squarespace-shaped zone above, or a delegated zone created outside this
  # root (product_dns_zone_id; see docs/operations/DOMAIN-DNS-READINESS.md). This root only
  # manages records, never the delegated zone itself.
  product_dns_enabled = var.squarespace_hosted_zone_enabled || var.product_dns_zone_id != ""
  hosted_zone_id = (
    var.squarespace_hosted_zone_enabled ? aws_route53_zone.production[0].zone_id : var.product_dns_zone_id
  )

  # Squarespace requires four A records for apex domain hosting.
  squarespace_ips = [
    "198.185.159.144",
    "198.185.159.145",
    "198.49.23.144",
    "198.49.23.145",
  ]
}

# Apex domain → Squarespace (A records)
resource "aws_route53_record" "squarespace_apex" {
  count   = var.squarespace_hosted_zone_enabled ? 1 : 0
  zone_id = local.hosted_zone_id
  name    = var.amplify_domain_name
  type    = "A"
  ttl     = 3600
  records = local.squarespace_ips
}

# www → Squarespace (CNAME), only when no Amplify app serves www (the Olympus
# app on production, the unified site on staging).
resource "aws_route53_record" "squarespace_www" {
  count   = var.squarespace_hosted_zone_enabled && !contains(keys(local.amplify_host_apps), "www") ? 1 : 0
  zone_id = local.hosted_zone_id
  name    = "www.${var.amplify_domain_name}"
  type    = "CNAME"
  ttl     = 3600
  records = ["ext-cust.squarespace.com"]
}

# Squarespace domain verification (CNAME)
resource "aws_route53_record" "squarespace_verify" {
  count   = var.squarespace_hosted_zone_enabled && var.squarespace_verification_code != "" ? 1 : 0
  zone_id = local.hosted_zone_id
  name    = var.squarespace_verification_code
  type    = "CNAME"
  ttl     = 3600
  records = ["verify.squarespace.com"]
}

# ---------------------------------------------------------------------------
# 13. Product subdomain DNS records (Route 53 opt-in)
# When Route 53 is explicitly delegated, point product subdomains at the DNS
# targets returned by each Amplify custom-domain association. The app default
# domain is only a fallback for the transitional non-associated shape.
# ---------------------------------------------------------------------------

locals {
  # Host prefix -> the Amplify app that serves it.
  amplify_host_apps = merge(
    { for k, v in local.amplify_apps : v.subdomain => k if !contains(local.site_host_owner_apps, k) },
    contains(keys(local.amplify_apps), "aether-marketing") ? { for p in local.site_host_prefixes : p => "aether-marketing" } : {},
  )
  # Host prefix -> the dns_record its association reports.
  amplify_host_dns_records = merge(
    { for k, a in aws_amplify_domain_association.frontend : one(a.sub_domain).prefix => one(a.sub_domain).dns_record },
    { for sub in flatten(aws_amplify_domain_association.site[*].sub_domain) : sub.prefix => sub.dns_record },
  )
}

resource "aws_route53_record" "amplify_subdomain" {
  for_each = local.product_dns_enabled ? local.amplify_host_apps : {}
  zone_id  = local.hosted_zone_id
  name     = "${each.key}.${var.amplify_domain_name}"
  type     = "CNAME"
  ttl      = 3600
  # Amplify reports each host's dns_record as "<prefix> CNAME <target>";
  # Route 53 takes only the target (the last token).
  records = [try(
    regex("[^ ]+$", trimspace(local.amplify_host_dns_records[each.key])),
    aws_amplify_app.frontend[each.value].default_domain,
  )]
}

# Records were keyed by app before hosts could share one.
moved {
  from = aws_route53_record.amplify_subdomain["olympus-marketing"]
  to   = aws_route53_record.amplify_subdomain["www"]
}

moved {
  from = aws_route53_record.amplify_subdomain["aether-marketing"]
  to   = aws_route53_record.amplify_subdomain["aether"]
}

moved {
  from = aws_route53_record.amplify_subdomain["aether-app"]
  to   = aws_route53_record.amplify_subdomain["app"]
}

# API subdomain → ALB (wired directly — the ALB is in this root module)
resource "aws_route53_record" "api" {
  count   = local.product_dns_enabled ? 1 : 0
  zone_id = local.hosted_zone_id
  name    = "api.${var.amplify_domain_name}"
  type    = "CNAME"
  ttl     = 300
  records = [module.alb.alb_dns_name]
}

# Certificate validation CNAMEs (Amplify-managed and ACM certificates). They
# are public, static values; keeping them here keeps renewals working once the
# zone is authoritative. Keys are relative to amplify_domain_name.
resource "aws_route53_record" "validation_cname" {
  for_each = local.product_dns_enabled ? var.product_dns_validation_cnames : {}
  zone_id  = local.hosted_zone_id
  name     = "${each.key}.${var.amplify_domain_name}"
  type     = "CNAME"
  ttl      = 3600
  records  = [each.value]
}

# Kyber operator console subdomain
resource "aws_route53_record" "kyber" {
  # Kyber is a workforce-only surface. No public DNS record is created unless
  # the operator explicitly enables an internal routing target.
  count   = local.product_dns_enabled && var.kyber_internal_dns_enabled && var.kyber_cname_target != "" ? 1 : 0
  zone_id = local.hosted_zone_id
  name    = "kyber.${var.amplify_domain_name}"
  type    = "CNAME"
  ttl     = 3600
  records = [var.kyber_cname_target]
}

# Status page subdomain, only when no Amplify app serves status.
resource "aws_route53_record" "status" {
  count   = local.product_dns_enabled && !contains(keys(local.amplify_host_apps), "status") && var.status_cname_target != "" ? 1 : 0
  zone_id = local.hosted_zone_id
  name    = "status.${var.amplify_domain_name}"
  type    = "CNAME"
  ttl     = 3600
  records = [var.status_cname_target]
}
