# Hosting and CI/CD recommendation

Amazon Bedrock is the model-inference layer, not a general host for this React frontend and FastAPI service. This project can use Bedrock after adding a provider implementation, but it does not currently implement Bedrock calls.

## Budget-first architecture

For the current Ollama design, use one Linux virtual server with enough RAM for the model, embedding model and API, with Docker Compose services for FastAPI, Ollama and a TLS reverse proxy. Keep Chroma and Ollama model weights on persistent volumes. Start capacity planning around 8 GB RAM and load-test; this is an estimate, not a guaranteed sizing result. A free static frontend host such as Cloudflare can serve the Vite build separately. Alternatively, serve frontend static files through the reverse proxy on the same server to avoid another hosting dependency.

Lightsail or Hetzner Cloud are candidates for the VM. Both charge for server resources. Ollama avoids model API bills but does not make cloud compute free. Free-tier app hosting with sleeping instances and ephemeral storage is a poor fit for an always-on local model plus persistent Chroma.

If the budget is strictly zero, host the static frontend on a free plan and keep the API/model local for development; that is not an always-on production deployment. Do not point a public frontend at `127.0.0.1` or expose an unauthenticated local model server.

## AWS/Bedrock architecture

- React/Vite frontend: Amplify Hosting, or S3 behind CloudFront.
- FastAPI: an EC2 instance with EBS for the initial single-process Chroma architecture, or ECS/Fargate after separating state appropriately.
- Generation: Bedrock through the runtime Converse API, using an IAM execution role rather than embedded AWS keys.
- Vector storage: keep Chroma on a supported persistent local volume for the single-instance setup. For independent replicas, migrate to a network vector service or another deployment-supported database. Do not share the current embedded Chroma database across replicas or casually place its SQLite files on a network filesystem.
- Ingestion: a separate controlled job that stages and publishes an index version, followed by the appropriate API refresh/restart. Do not re-ingest on every code deployment.
- Logs/metrics: platform stdout/log service plus the private authenticated metrics endpoint, optionally shipped to Grafana.

Before enabling Bedrock, select an available model and region, establish model access, add a `bedrock` generator provider using boto3, and test it against the same evidence/table validation paths. Grant only the required model invocation permissions to the application's IAM role. Set token limits and spending alarms. Existing `ollama` configuration does not automatically switch to Bedrock.

Bedrock Knowledge Bases is an optional managed replacement for parts of retrieval/ingestion; adopting it would be a migration, not a requirement for hosting this system.

## Git work prepared

Both existing repositories are on `master` with configured GitHub remotes. CI checks run on pushes and pull requests. New manual image-publishing workflows run tests first, build Docker images and publish a SHA-tagged image to GitHub Container Registry. They require a GitHub environment named `image-publishing`; configure any desired reviewer protection there. The frontend also requires an HTTPS `PUBLIC_API_URL` repository/environment variable. Real `.env` files are excluded from builds/commits. The backend `.env.example` had pre-existing local edits and was deliberately left out of this change.

Tracked Python bytecode and Chroma runtime database files were removed from Git tracking while retained locally. Existing history is not rewritten. A common-pattern scan of staged text found no AWS access-key/OpenAI-key/GitHub-token/private-key patterns; this is not a comprehensive secret-history audit.

These are local commits only until explicitly pushed. No AWS resources, cloud subscriptions, registries or deployed environments have been created by this work. No container build was verified locally because the Docker daemon was unavailable. Unit tests and the frontend production build were checked.

## Full pipeline to connect after choosing the host

1. Protect `master`; work in branches and merge reviewed pull requests.
2. Run backend tests, frontend tests/build, secret scanning and dependency/container checks. Add reviewed RAG quality gates separately from metric unit tests.
3. Build an immutable image tagged by commit SHA. For static frontend deployment, retain the built `dist` artifact with the correct public HTTPS API URL.
4. Publish the tested artifact/image to the selected registry. Use OIDC roles for AWS authentication instead of long-lived access keys.
5. Deploy the exact tested revision to staging. Inject credentials through the host's secret manager; never `VITE_` variables.
6. Check `/live`, `/ready` and a representative evidence/table question. Verify the persisted corpus version survived the rollout.
7. Promote to production through a protected GitHub environment. Keep the prior image and tested database backup for rollback.

Production deployment jobs and automatic promotion are not wired yet because the host/account, domain, budget and deployment credentials have not been selected. The manual GHCR workflow publishes an image; it is not a live deployment. Initial user authentication/rate limits and the other launch gaps in PRODUCTION_READINESS.md still apply.

## Official references

- Bedrock Converse: https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-runtime/client/converse.html
- Bedrock pricing: https://aws.amazon.com/bedrock/pricing/
- Amplify Hosting: https://docs.amplify.aws/react/deploy-and-host/amplify-hosting/
- Lightsail pricing: https://aws.amazon.com/lightsail/pricing/
- Hetzner Cloud: https://www.hetzner.com/cloud/
- Cloudflare static assets billing: https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/
- Render persistent disks: https://render.com/docs/disks
- GitHub Actions AWS OIDC: https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws
