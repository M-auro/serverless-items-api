# Serverless Items API: architecture and rationale

This technical challenge demonstrates a small, reproducible AWS application
that accepts JSON, persists it, and generates a weekly summary. The application
uses **Python 3.13**, **AWS SAM**, and managed AWS services.

## Documentation

- **This README:** what we built, why we chose it, and its trade-offs.
- [Deployment guide](DEPLOYMENT.md): prerequisites, deployment, verification,
  troubleshooting, updates, and cleanup.

## Mapping the solution to the challenge

| Challenge requirement | Our implementation |
| --- | --- |
| An endpoint accepting JSON | API Gateway HTTP API with `POST /items` |
| Persist submitted data | Python Lambda writes to DynamoDB |
| Optional weekly summary stored as a file | EventBridge Scheduler invokes a second Lambda that counts items and writes JSON to S3 |
| Infrastructure as code, without Terraform | AWS SAM template transformed into CloudFormation |
| Preferably Python source code | Two Python handlers using `boto3` |
| Deployment documentation | [Deployment guide](DEPLOYMENT.md) |
| High-level CI/CD description | Proposed GitHub Actions flow below; pipeline implementation is deferred |
| Suitable for a small, low-cost exercise | On-demand services, no always-running servers; actual Free Tier coverage must be checked |

## Architecture

![Serverless Items API AWS architecture](technical_challenge.png)

```text
REQUEST FLOW
Client
  | POST /items with a JSON object
  v
API Gateway HTTP API
  |
  v
create_item Lambda ---- PutItem ----> DynamoDB items table
  |
  +---- HTTP 201 only after a successful write ----> Client

SCHEDULED FLOW
EventBridge Scheduler (Monday, 00:00 UTC)
  |
  v
weekly_summary Lambda ---- Scan COUNT ----> DynamoDB items table
  |
  +---- PutObject ----> Private, versioned S3 summary bucket

Both Lambda functions ----> CloudWatch Logs (14-day retention)
```

SAM deploys the resources together as one CloudFormation stack. The stack name
is chosen at deployment time; the verified demonstration used
`serverless-mauro-app` in `eu-central-1`.

## Why these choices?

### API Gateway HTTP API

An HTTP API provides the HTTPS entry point and Lambda integration without
operating a web server. We do not need REST API-specific features such as usage
plans or API keys for this exercise, so a REST API would add unnecessary scope.

### Two Python Lambda functions

Lambda suits short, event-triggered work and avoids an always-running server.
The API function handles validation and persistence; the summary function
handles aggregation and report storage. Separating them keeps responsibilities,
timeouts, and application permissions independent.

We use the standard library and `boto3`, rather than a web framework, because
there is only one HTTP route. AWS clients are cached for reuse within a warm
execution environment.

### DynamoDB with on-demand capacity

The challenge requires persistence, not joins or relational queries. DynamoDB
fits a simple ID-based data model and does not require database server
management or capacity planning in on-demand mode.

Each stored item has:

| Attribute | Meaning |
| --- | --- |
| `id` | Server-generated UUID and partition key |
| `created_at` | Server-generated UTC timestamp |
| `payload` | Original JSON request text, stored as a string |

The payload is deliberately opaque: it preserves arbitrary JSON without
introducing a domain schema or DynamoDB numeric-conversion logic. Individual
payload fields are **not** separately queryable attributes. If future
requirements introduce queries by business fields, we would redesign the data
model and indexes around those access patterns.

### EventBridge Scheduler and S3

Scheduler triggers the report every Monday at 00:00 UTC using
`cron(0 0 ? * MON *)`. This avoids an always-running cron process. No
multi-step orchestration is needed, so Step Functions would be unnecessary.

S3 is suitable for a stored summary file. Reports use
`summaries/YYYY-MM-DD.json`, where the date comes from the function's execution
time. Repeated runs on the same day replace the current object at that key;
versioning preserves previous versions.

Example:

```json
{
  "generated_at": "2026-12-17T12:09:33.589223+00:00",
  "total_items": 1
}
```

The report is the **total number of items in the table**, not the number created
in the previous week.

### AWS SAM and a single stack

SAM keeps the functions, routes, schedule, storage, and permissions in a
reviewable YAML template. It creates the Lambda integration and required IAM
roles through CloudFormation, making deployment repeatable without manually
assembling the application in the console.

For this small workload, one stack is easier to understand and deploy than
nested stacks. No VPC, NAT gateway, containers, custom domain, or Terraform
configuration is required.

## API behavior

Send a JSON object, for example:

```json
{"name": "notebook", "quantity": 2}
```

The function accepts objects, including an empty object, up to 64 KiB of
UTF-8 request-body bytes. It also decodes API Gateway base64-encoded bodies.
There is no required business-field schema or content-type enforcement in the
handler.

| Status | Meaning |
| --- | --- |
| `201` | DynamoDB write succeeded; response contains `id` and `created_at` |
| `400` | Missing, invalid, or non-object JSON, including invalid base64 |
| `413` | Decoded request body exceeds the size limit |
| `500` | AWS persistence operation failed; details are logged, not returned |

Each request creates a new item. There is no idempotency key: retrying a request
can create duplicates, including after an ambiguous network failure.

## Counting: deliberate simplification

The summary uses a DynamoDB scan paginator and sums the `Count` from every
page, including when the scan spans multiple pages. `Select=COUNT` avoids
returning item contents but **does not eliminate the read cost of a full scan**.

Strongly consistent reads improve visibility of completed writes, but a scan
is not a point-in-time snapshot. Concurrent writes can affect the count.
This is acceptable for a small demonstration dataset, not an exact financial
or transactional report. The summary function has a 60-second timeout.

At larger scale, we would evaluate a transactionally maintained counter or a
stream-driven aggregation design, based on the required consistency and write
behavior, rather than continuing to scan an unbounded table.

## Security, operations, and resource ownership

- The endpoint is **public and unauthenticated** for demonstration purposes.
  Do not send sensitive data. Anyone with the URL can submit items and generate
  charges. Production needs authentication and an abuse-protection strategy.
- The API function can write only to the application table. The summary
  function can scan that table and write only to the bucket's `summaries/`
  prefix. SAM also supplies Lambda logging permissions.
- DynamoDB uses server-side encryption. S3 blocks public access, encrypts
  objects, and has a policy denying non-TLS requests.
- CloudWatch log groups retain logs for 14 days. There are no configured
  alarms, custom API throttling settings, dead-letter queues, or automatic
  report-failure notifications.
- Scheduler delivery failures and Lambda asynchronous execution failures are
  different failure boundaries. A production design would monitor both and
  configure appropriate retry/failure destinations.
- DynamoDB and S3 use `Retain` for deletion and replacement to protect data.
  Removing the stack does not remove these resources or stop their storage
  charges. Cleanup is explicit and documented.
- Taggable resources use `ManagedBy=aws-sam` and
  `Application=app-serverless`. SAM propagates tags to supported generated
  resources, and deployment passes stack tags. Individual Scheduler schedules,
  bucket policies, and Lambda permissions do not support resource tags.
  The separate SAM artifact bucket is outside this template and may be shared.

## Cost and the Free Tier requirement

We chose services suitable for a very small workload and avoided always-running
compute and NAT gateways. However, this is **not a guarantee of zero cost**.
Free Tier eligibility depends on account status, credits, service allowances,
and usage. In particular, on-demand DynamoDB requests are not covered by the
provisioned-capacity allowance.

Before deployment, check current regional pricing and account eligibility.
If strict zero-spend is required, use the challenge's permitted local or
conceptual alternative, or adjust the capacity model after reviewing the
account's allowances. Set a budget alert, noting that it is not a spending cap.

## Verification completed

The manual demonstration verified:

1. Nine mocked unit tests passed.
2. Basic SAM template validation and both function builds succeeded.
3. CloudFormation created the application stack.
4. `POST /items` returned `201`.
5. A strongly consistent DynamoDB read returned the submitted item.
6. Manual summary invocation returned `total_items: 1`.
7. Reading the S3 object confirmed the stored report.

The weekly schedule was deployed, but an automatic weekly execution has not
yet been observed. The manual invocation validates the report logic, not
Scheduler's end-to-end delivery. Basic validation is not a full compliance or
security assessment.

## Proposed CI/CD: GitHub Actions

The pipeline is planned, **not implemented**. We intentionally proved manual
deployment first so the pipeline can automate a known working process.

```text
Feature branch -> pull request -> tests + template lint + build -> review
  -> merge to main -> GitHub OIDC / scoped AWS role -> SAM deploy
  -> smoke test -> deployment result
```

Pull requests would run unit tests, `sam validate --lint`, and `sam build`
without production credentials. Deployment would use a protected GitHub
environment, optional approval, and an AWS IAM role assumed through GitHub
OIDC, rather than stored long-lived AWS keys. Smoke tests would verify the API
and persistence; a controlled summary invocation could verify report storage.
The deployment IAM role still needs to be designed and provisioned.

## Source map

- [template.yaml](template.yaml): infrastructure, schedule, tags, and policies.
- [create_item.py](src/create_item.py): validation and item creation.
- [weekly_summary.py](src/weekly_summary.py): paginated count and S3 output.
- [requirements.txt](src/requirements.txt): runtime dependencies.
- [tests/](tests/): AWS-mocked behavior tests.
