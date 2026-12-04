# RUNBOOK: from first run to final submission

> The step-by-step guide for the project. Each phase gives the goal, the commands, and the **evidence** (screenshots or files) to collect for the deliverables.
> Project: IT Helpdesk Ticketing System (DEPI AWS Track, Project 5).

---

## 0. The big picture

```
Developer --PR--> GitHub --> [ Gitleaks > Semgrep > Trivy > pytest > image scan ]
                                  | (all must pass)
                                  v  merge to main
                      sign Lambda code > sam deploy > ZAP scan
                                  v
 Postman --> WAF --> API Gateway (Cognito) --> 3 Lambda --> DynamoDB (+ audit)
                                  |                 \--> S3 (GuardDuty scans files)
                                  \--> SQS --> ECS Fargate worker --> Email + Chat
```

| Part | Location | Purpose |
|---|---|---|
| API logic | `functions/tickets`, `comments`, `attachments` | Three Python Lambda functions |
| Authorization rules | `functions/shared/auth.py`, `rules.py` | Who may see and change what |
| Input validation | `functions/shared/validation.py` | Rejects anything unexpected |
| Worker (container) | `worker/` | Sends email and chat messages from the queue |
| Infrastructure | `template.yaml` (application), `baseline.yaml` (account) | Everything is Infrastructure as Code |
| Pipeline | `.github/workflows/ci.yml` | Security gates and deployment |
| Tests | `tests/` (38 unit tests), `postman/` (33 API security requests) | |

**Golden rule:** do everything that does not need AWS first (phases 1 and 2). Money is only spent while resources run on AWS.

---

## 1. Locally on your laptop (free). Everyone should do this

Requirements: Git, Python 3.12+, Docker Desktop (only for the image build), AWS CLI v2, AWS SAM CLI, Postman.

> **Shell note.** Most commands in this runbook are written for bash (macOS, Linux, or **Git Bash**, which is installed with Git for Windows).
> On Windows you can use PowerShell for phase 1 (below), but for the AWS phases (3 onward) use Git Bash or WSL so that `export`, `$REGION` and `scripts/*.sh` work as written.

**Windows (PowerShell)**
```powershell
cd aws-devsecops-helpdesk                    # or the folder name you unzipped
python -m venv .venv
.\.venv\Scripts\Activate.ps1                 # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install pytest
pytest -q                                    # expected: 38 passed
python scripts\local_demo.py                 # see the API behave, no AWS needed
docker build -t p5-worker worker/            # builds the worker image (needs Docker Desktop running)
```

**macOS / Linux / Git Bash**
```bash
cd aws-devsecops-helpdesk                    # or the folder name you unzipped
python -m venv .venv
source .venv/bin/activate                    # Git Bash on Windows: source .venv/Scripts/activate
pip install pytest
pytest -q                                    # expected: 38 passed
python scripts/local_demo.py                 # see the API behave, no AWS needed
docker build -t p5-worker worker/            # builds the worker image
```

`scripts/local_demo.py` runs the real Lambda handlers against in-memory fakes and prints every request with its HTTP status. You will see ownership checks (404 for other people's tickets), the ACCESS-queue rule (403), validation errors, and the attachment scan gate (409 until the file is clean).

**Evidence:** screenshot of `38 passed` and of the demo output.

---

## 2. GitHub (free)

1. Create a repository (for example `aws-devsecops-helpdesk`) and push the code:
   ```bash
   git init && git add . && git commit -m "Initial commit" && git branch -M main
   git remote add origin https://github.com/<OWNER>/aws-devsecops-helpdesk.git && git push -u origin main
   ```
2. **Branch protection** (Settings > Branches > Add rule > `main`): require a pull request, require 1 approval from someone other than the author, and require these status checks: `Secrets scan`, `SAST`, `SCA and IaC`, `Unit tests and template lint`, `Build and scan the worker image`. This is Week 1 evidence for the secure SDLC.
3. From now on **no direct pushes to `main`**. Every change goes through a pull request from a feature branch (`feature/<name>-<task>`).

**Evidence:** screenshot of the branch protection rule and of the first pipeline run (green, or red with an explanation).

---

## 3. AWS account (once; Ahmed and Abdlrahman)

> Cost: a new account usually comes with a free plan or welcome credits. Check the terms when you sign up.
> Billed by the hour: Fargate task, WAF, KMS key, GuardDuty, Config. **Build in one or two days and tear down afterwards.**

1. Create the account, enable **MFA on the root user**, and stop using root. (Evidence: MFA enabled.)
2. Choose **one Region** where every service in the design is available (for example `eu-central-1`) and use it everywhere.
3. **IAM Identity Center**: create users for the team (6) with MFA. Admin access for Abdlrahman and Ahmed only; the rest get developer access.
4. **Baseline stack** (OIDC trust, roles, ECR, Signer, CloudTrail, GuardDuty, Budget):
   ```bash
   export REGION=eu-central-1
   aws cloudformation deploy --template-file baseline.yaml --stack-name p5-helpdesk-baseline \
     --capabilities CAPABILITY_NAMED_IAM --region $REGION \
     --parameter-overrides GitHubRepo=<OWNER>/aws-devsecops-helpdesk BudgetEmail=<your-email> BudgetUsd=20
   aws cloudformation describe-stacks --stack-name p5-helpdesk-baseline --region $REGION \
     --query "Stacks[0].Outputs" --output table
   ```
   If the account already has the GitHub OIDC provider or GuardDuty enabled, pass `CreateOidcProvider=false` or `CreateGuardDutyDetector=false`.
5. **Inspector enhanced scanning** for ECR (Week 3 evidence):
   ```bash
   aws inspector2 enable --resource-types ECR --region $REGION
   ```
6. **AWS Config**: Console > Config > Get started > record all resources. Then deploy the conformance pack (Fatma):
   ```bash
   aws configservice put-conformance-pack --conformance-pack-name p5-helpdesk \
     --template-body file://config/conformance-pack.yaml --region $REGION
   ```
7. **SES**: Console > SES > Verified identities. Verify the sender address (`SENDER_EMAIL`) **and the e-mail addresses of the test users**. A new account is in sandbox mode and only sends to verified addresses.
8. **Chat webhook**: create a webhook in Discord or Slack and store it:
   ```bash
   aws secretsmanager create-secret --name p5-helpdesk/chat-webhook \
     --secret-string "https://discord.com/api/webhooks/XXXX" --region $REGION
   # copy the ARN it returns (it becomes the GitHub secret CHAT_SECRET_ARN)
   ```
9. Never put keys or secrets in the code or in GitHub other than the items listed in phase 4. The pipeline uses OIDC, not access keys.

**Evidence:** screenshots of MFA, Identity Center users, baseline stack `CREATE_COMPLETE`, Budget, CloudTrail, GuardDuty and Config rules.

---

## 4. Connect GitHub to AWS

Settings > Secrets and variables > Actions:

| Type | Name | Value |
|---|---|---|
| Secret | `AWS_DEPLOY_ROLE_ARN` | Baseline output `DeployRoleArn` |
| Secret | `CFN_EXEC_ROLE_ARN` | Baseline output `CfnExecRoleArn` |
| Secret | `ALARM_EMAIL` | Team e-mail for alarms |
| Secret | `CHAT_SECRET_ARN` | ARN from step 8 above |
| Variable | `DEPLOY_ENABLED` | Set to `true` only when everything below is filled in. Until then the deploy job is skipped. |
| Variable | `AWS_REGION` | Your Region, for example `eu-central-1` |
| Variable | `SAM_ARTIFACTS_BUCKET` | Baseline output `SamArtifactsBucket` |
| Variable | `SENDER_EMAIL` | Verified SES address (or empty to skip e-mail) |
| Variable | `WORKER_DESIRED_COUNT` | `0` at first |
| Variable | `SIGNING_PROFILE_NAME`, `SIGNING_PROFILE_ARN` | **Leave empty for the first deploy.** Enable signing in phase 6. |

---

## 5. First deploy (Weeks 1 and 2 on AWS)

1. Open a pull request, wait for all checks to pass, then merge to `main`.
2. The **Sign, deploy and DAST** job pushes the image to ECR, runs `sam build`, runs `sam deploy`, then runs ZAP.
3. The first run may fail for a common reason (see section 12). Fix it and push a new commit.
4. After the stack succeeds, **confirm the SNS subscription** that arrives in the alarm mailbox.
5. Start the worker: set `WORKER_DESIRED_COUNT` to `1` and run the workflow again (Actions > Run workflow).
6. Read the outputs:
   ```bash
   aws cloudformation describe-stacks --stack-name p5-helpdesk --region $REGION --query "Stacks[0].Outputs" --output table
   ```

**Evidence:** green pipeline run, stack events, screenshot of the outputs.

---

## 6. Enable code signing (Week 1: artifact signing)

After a first deploy succeeds without signing:
1. Set the variables `SIGNING_PROFILE_NAME` (baseline output `SigningProfileName`, `p5_helpdesk_signing`) and `SIGNING_PROFILE_ARN` (output `SigningProfileVersionArn`).
2. Run the workflow again. Lambda code is now signed, and Lambda refuses unsigned code (`UntrustedArtifactOnDeployment: Enforce`).
3. **Test:** try `aws lambda update-function-code` with a plain, unsigned zip. It must fail. Screenshot it.

---

## 7. Users and testing

```bash
# creates 6 users: employee1, employee2, agent-hw, agent-net, agent-acc, admin
scripts/create_users.sh <UserPoolId> <email-prefix> <email-domain>
```
Each user receives a temporary password by e-mail. The first sign-in forces a new password and **MFA setup** (authenticator app).

**Getting a token in Postman** (once per user):
1. Authorization > Type **OAuth 2.0** > Grant type **Authorization Code (With PKCE)**.
2. Auth URL `<HostedUiDomain>/oauth2/authorize`, Access Token URL `<HostedUiDomain>/oauth2/token`.
3. Client ID = `UserPoolClientId`, Callback URL = `https://oauth.pstmn.io/v1/callback`, Scope = `openid email profile`.
4. Click Get New Access Token and use the **ID token** (not the access token) as the token value. The API Gateway authorizer validates the ID token because it carries `cognito:groups` and `custom:queue`.

Then import `postman/helpdesk.postman_collection.json`, fill the collection variables (`baseUrl` = output `ApiUrl`, plus `employeeToken`, `employee2Token`, `agentHwToken`, `agentAccToken`, `adminToken`) and **run the collection**. Its 33 requests test missing tokens, cross-user leakage, injection, card numbers, `.har` files and the workflow rules.

> Tokens expire after 60 minutes. Never commit them (`.gitignore` blocks `postman/*.env.json`).

Synthetic data: `API_URL=... EMPLOYEE_TOKEN=... python3 scripts/seed_tickets.py 10`

**Evidence:** the Collection Runner result, especially the expected 401/403/404/400 responses.

---

## 7b. Web app (optional client, replaces Postman for demos)

The folder `web/` is a static page (HTML, CSS, JavaScript). It signs in through the Cognito Hosted UI (PKCE, MFA) and calls the same API. It stores no secrets and uses no `innerHTML`.

1. After the first deploy, read the stack outputs:
   ```bash
   aws cloudformation describe-stacks --stack-name p5-helpdesk --query "Stacks[0].Outputs" --output table
   ```
2. Edit `web/config.js` with `ApiUrl`, `HostedUiDomain` and `UserPoolClientId`. These values are public, not secrets.
3. Commit and push. The workflow `web` publishes `web/` to GitHub Pages. One-time setting: **Settings > Pages > Source: GitHub Actions**.
4. Open `https://<OWNER>.github.io/aws-devsecops-helpdesk/`. If your GitHub user is not `fatmaelgaml`, deploy the stack with `WebOrigin=https://<owner>.github.io` (CORS and the Cognito redirect use it).
5. To try it on your laptop instead: `cd web && python -m http.server 8080`, open `http://localhost:8080/`, and deploy once with `WebOrigin=http://localhost:8080`.

Roles in the page: Employees create tickets and upload files; Agents and Admins change status. The API still enforces every rule, the page only hides buttons.

---

## 8. Week 3: container and monitoring

- Check the worker: ECS > Cluster `p5-helpdesk` > Service > Task (RUNNING). Logs are in `/helpdesk/worker`.
- Create a new ticket. A chat message and an e-mail should arrive. If not, check the logs and the dead-letter queue.
- **ECR scan results:** ECR > Repository > Images > Scan findings (basic scan on push plus Inspector enhanced scanning).
- **Runtime security:** GuardDuty > Runtime Monitoring (the agent is added to Fargate automatically).
- **Dashboard:** CloudWatch > Dashboards > `p5-helpdesk`. **Tracing:** X-Ray service map.
- **Container controls to explain:** non-root user, read-only root file system, all Linux capabilities dropped, security group with no inbound rules, secret injected from Secrets Manager (not baked into the image), immutable image tags.

> Kubernetes network policies are replaced by security groups because the design uses ECS (decision D6).

---

## 9. Week 4: resilience and incident response (Ahmed)

First make sure the table holds data, and screenshot the AWS Backup plan (Backup > Backup plans > `p5-helpdesk-daily`).

**RT-1: restore the table and time it against RPO/RTO**
```bash
date -u +%FT%TZ                                  # note the time before the "mistake"
# make a deliberate bad change (delete or edit a ticket in the console)
aws dynamodb restore-table-to-point-in-time --source-table-name p5-helpdesk-tickets \
  --target-table-name p5-helpdesk-tickets-restored \
  --restore-date-time <ISO time before the mistake> --region $REGION
time aws dynamodb wait table-exists --table-name p5-helpdesk-tickets-restored --region $REGION
aws dynamodb scan --table-name p5-helpdesk-tickets-restored --select COUNT --region $REGION
```
Report RPO (about one to five minutes with point-in-time recovery) and RTO (the measured time). Delete the restored table afterwards.

**RT-2: worker failure**
```bash
TASK=$(aws ecs list-tasks --cluster p5-helpdesk --query 'taskArns[0]' --output text --region $REGION)
aws ecs stop-task --cluster p5-helpdesk --task $TASK --region $REGION
# create a ticket while the task is down: ECS starts a replacement and the queued message is still delivered
```

**RT-3: malformed message goes to the dead-letter queue**
```bash
aws sqs send-message --queue-url <QueueUrl> --message-body 'not json' --region $REGION
# after 3 failed attempts (about 3 minutes) it lands in the DLQ and the alarm `p5-helpdesk-dlq-not-empty` e-mails the team
```

**Incident playbooks (for the tabletop exercise)**
- **IR-1, compromised account:** `aws cognito-idp admin-disable-user` and `admin-user-global-sign-out`; review the audit events (`AUDIT#<date>` items) and CloudTrail.
- **IR-2, malicious attachment:** upload the standard **EICAR test file** (a harmless antivirus test string from eicar.org) through a pre-signed POST. GuardDuty reports THREATS_FOUND, the alarm arrives, and a download attempt returns 409. **Never upload real malware.**
- **IR-3, leaked secret:** rotate the webhook secret, temporarily remove the OIDC trust, review CloudTrail, redeploy from a clean commit.

**Cognito users are not covered by AWS Backup.** Run `scripts/export_users.sh <UserPoolId>` before the demo.

**Evidence:** RT-1 timings, stop-task and replacement, DLQ message and alarm, backup plan, Config compliance dashboard.

---

## 10. Deliverables map (Brief) to where the evidence is

| Week | Deliverable | Source |
|---|---|---|
| 1 | Secure pipeline architecture | `.github/workflows/ci.yml` and Figure 11 of the design document |
| 1 | Threat model | STRIDE table (design document, Section 4.3), completed by Alaa |
| 1 | Secure coding checklist | Written by Alaa from `validation.py` and `auth.py` |
| 1 | SAST/DAST/SCA results | Actions artifacts: `semgrep-sarif`, `trivy-fs-sarif`, ZAP report |
| 1 | Secrets management plan | Gitleaks, Secrets Manager, OIDC (no stored keys) |
| 2 | Serverless API deployment | Stack `p5-helpdesk` and `docs/openapi.yaml` |
| 2 | Cognito auth flow | Design Section 5.4 and sequence diagram (Figure 7) |
| 2 | API security test report | Postman collection results and ZAP |
| 2 | WAF rules | `ApiWebAcl` in `template.yaml` and WAF sampled requests |
| 2 | IAM least-privilege roles | Design Section 5.8 and IAM Access Analyzer findings |
| 3 | Secure container pipeline | Jobs `image` and the push step |
| 3 | ECR scan results and ECS controls | Section 8 |
| 3 | Monitoring dashboard | CloudWatch dashboard `p5-helpdesk` |
| 4 | Compliance control matrix | Fatma. GDPR principles apply. HIPAA and PCI-DSS are *not applicable by design*: there is no health or card data, and the API rejects card numbers |
| 4 | Backup/DR plan and resilience test | Section 9 and design Section 5.11 |
| 4 | App security report and final presentation | Assembled by Abdlrahman |

---

## 11. Teardown (after the evidence is saved and the work is submitted)

```bash
scripts/teardown.sh $REGION
aws cloudformation delete-stack --stack-name p5-helpdesk-baseline --region $REGION   # after emptying its buckets
```
Also delete by hand: the Config recorder and conformance pack, and the Secrets Manager secret. Check Billing to confirm nothing is still running.

---

## 12. If something fails (common causes)

| Symptom | Likely cause and fix |
|---|---|
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | Wrong repo name in `GitHubRepo`, running from a branch other than `main`, or the job uses `environment:` (this changes the OIDC subject). |
| Gitleaks asks for a licence | The action is free for personal repositories. Organizations need `GITLEAKS_LICENSE`. Alternative: run the gitleaks CLI. |
| Trivy fails on `template.yaml` | Read the finding. For a false positive add a `.trivyignore` entry **with a written reason**. |
| `sam deploy` fails on `MalwareProtectionPlan` | Check the Region supports GuardDuty Malware Protection for S3 and that the role and event pattern match the current AWS documentation. If it still fails, comment it out temporarily and enable it in the console. |
| ECS service will not start | The image tag is not in ECR, `WORKER_DESIRED_COUNT` is still 0, or the secret ARN is wrong. Check Service > Events. |
| 403 from API Gateway without our message | Wrong token (use the ID token) or the WAF blocked the request (WAF > Sampled requests). |
| E-mail does not arrive | SES sandbox: the recipient must be verified. |

---

## 13. Known limitations (state these openly in the presentation)

- **`cfn-exec-role` has AdministratorAccess** because the stack creates IAM roles, WAF and a VPC. The `github-deploy-role` is small. Improvement: use IAM Access Analyzer policy generation to reduce it.
- When an admin assigns a ticket, the code checks that `assigneeSub` looks like a UUID but does **not** check that the person is an agent of that queue (that needs an extra Cognito lookup).
- The admin list has no pagination (latest 25 tickets across all queues).
- The ZAP baseline runs without signing in (it only sees 401 responses). The signed-in scan is run by hand on Day 3.
- One Region and no cross-region backup, on purpose, so personal data stays in one Region.
- No web front end. The demo uses Postman (decision D10).
- Not yet exercised against real AWS: the CloudFormation deployment, the Docker build and the GitHub Actions run. Expect to fix small issues on the first deploy.