# Transform OpenAPI APIs into MCP tools with Bedrock AgentCore Gateway

This starter shows how to take an **OpenAPI** spec (JSON/YAML), turn each operation into an **MCP tool**, and expose them via **Amazon Bedrock AgentCore Gateway** with **Amazon Cognito (CUSTOM_JWT)** for inbound auth and an **API Key credential provider** for outbound auth.

> ⚠️ NASA's **InSight Mars Weather API** is archived and often unavailable since the mission ended in 2022. We include its OpenAPI sample for demonstration only. For a live NASA API, use the included **APOD** OpenAPI file instead.

## What you get

- `utils.py` – helper functions for IAM role, Cognito pool + resource server + M2M client, and token retrieval.
- `scripts/gateway_setup.py` – one-time setup: IAM role, Cognito authorizer, Gateway, credential provider, and OpenAPI target (S3).
- `scripts/agent_demo.py` – optional Strands/MCP demo client: lists tools via MCP and invokes the tool.
- `openapi-specs/nasa_mars_insights_openapi.json` – sample OpenAPI for the (archived) InSight weather endpoint.
- `openapi-specs/nasa_apod_openapi.json` – live NASA **APOD** OpenAPI fallback; swap this into the target to test end‑to‑end.

## Quick start

1) **Install** (Python 3.10+)
```bash
pip install -r requirements.txt
```
If you hit pydantic version issues, pin exactly:
```bash
pip install 'pydantic==2.7.2' 'pydantic-core==2.27.2' --force-reinstall
```

2) **AWS creds**: ensure your default profile can create IAM, Cognito, S3, and AgentCore Gateway resources.

3) **Run setup**
```bash
python scripts/gateway_setup.py
```
It will print the **Gateway ID** and **Gateway URL**.

4) **Run the agent demo** (optional)
```bash
python scripts/agent_demo.py
```
If you don't have Strands/MCP libraries, this script degrades gracefully and prints how to install alternatives.

## Switch to APOD (live API)

If the InSight API is down, edit `scripts/gateway_setup.py` and set:
```python
file_path = 'openapi-specs/nasa_apod_openapi.json'
object_key = 'nasa_apod_openapi.json'
targetname = 'DemoOpenAPITargetS3Apod'
api_key_param_name = 'api_key'
credential_location = 'QUERY_PARAMETER'
```
Re-run `gateway_setup.py` to create a new target.

## Clean up

- Delete the Gateway and targets, Cognito user pool + app client, the IAM role and inline policy, and the S3 bucket.
- Use `utils.delete_gateway(...)` for the Gateway; other resources may need manual deletion in your account.

## Notes

- Tool names are derived from the OpenAPI operationId and target name. You’ll typically see
  `{target}___{operationId}` in ListTools.
- Strands client talks MCP to the Gateway using an Authorization bearer token from Cognito.
- Outbound auth is provided by an API Key Credential Provider you configure once and attach to each OpenAPI target.
