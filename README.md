# aws-devsecops-helpdesk: Secure IT Helpdesk Ticketing System
DEPI AWS Track · Project 5 · *Secure Cloud Applications, DevOps & Compliance by Design*

A ticketing API on AWS for three roles (Employees, Agents, Admins) built to show security in every phase:
secure CI/CD, serverless API security, container security, and compliance/resilience.

| Layer | Technology |
|---|---|
| Identity | Amazon Cognito (mandatory MFA, PKCE, 3 groups, `custom:queue`) |
| Edge | AWS WAF + API Gateway (REST, request models, throttling) |
| Logic | 3 × AWS Lambda (Python 3.12) with one least-privilege role each |
| Data | DynamoDB single table (KMS, PITR, add-only audit items), S3 attachments (KMS, versioned, GuardDuty malware scan) |
| Messaging | SQS + dead-letter queue |
| Container | ECS Fargate notification worker (non-root, read-only FS, no inbound), ECR with scanning |
| Delivery | GitHub Actions: Gitleaks, Semgrep, Trivy, pytest, signed Lambda code, OIDC deploy, ZAP |
| Operations | CloudWatch dashboard + alarms, X-Ray, CloudTrail, GuardDuty, AWS Config, AWS Backup |

## Quick start
```bash
pip install pytest && pytest -q          # business rules, no AWS needed
python scripts/local_demo.py             # watch the API behave, no AWS needed
```
Everything else (accounts, pipeline, deploy, tests, teardown) is in **[RUNBOOK.md](RUNBOOK.md)**.

## Layout
```
functions/        tickets, comments, attachments + shared (auth, rules, validation, db, ...)
worker/           notification worker + Dockerfile
template.yaml     application stack (AWS SAM)         baseline.yaml   account baseline
.github/workflows/ci.yml                              config/         AWS Config conformance pack
tests/            unit tests (38)                      postman/        API security test collection
docs/openapi.yaml API contract                         scripts/        users, seed data, export, teardown
```
Synthetic data only. Never enter real personal, health or payment-card data.
