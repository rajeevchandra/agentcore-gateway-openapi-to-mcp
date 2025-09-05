# scripts/gateway_setup.py
import os
import sys
import json
from datetime import datetime
from botocore.exceptions import ClientError
import boto3

# Make utils.py importable when running as a script
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import utils  # noqa: E402

# ---------------- Config ----------------
REGION = os.environ.get("AWS_DEFAULT_REGION", os.environ.get("AWS_REGION", "us-east-1"))
USE_APOD = os.environ.get("USE_APOD", "0") in ("1", "true", "True")

NASA_API_KEY = os.environ.get("NASA_API_KEY", "").strip()
if not NASA_API_KEY:
    raise SystemExit("Set NASA_API_KEY (your api.nasa.gov key) and run again.")

# Optional: force reuse of a specific existing Gateway (if you already know the ID)
EXISTING_GATEWAY_ID = os.environ.get("GATEWAY_ID", "").strip()

USER_POOL_NAME = "sample-agentcore-gateway-pool"
RESOURCE_SERVER_ID = "sample-agentcore-gateway-id"
RESOURCE_SERVER_NAME = "sample-agentcore-gateway-name"
CLIENT_NAME = "sample-agentcore-gateway-client"

BASE_GATEWAY_NAME = "DemoGWOpenAPIAPIKeyNasaOAI"  # base name; script will add suffix if needed

# OpenAPI selection
if USE_APOD:
    file_path = "openapi-specs/nasa_apod_openapi.json"
    object_key = "nasa_apod_openapi.json"
    target_base = "DemoOpenAPITargetS3Apod"
    api_key_param_name = "api_key"
    credential_location = "QUERY_PARAMETER"
else:
    file_path = "openapi-specs/nasa_mars_insights_openapi.json"
    object_key = "nasa_mars_insights_openapi.json"
    target_base = "DemoOpenAPITargetS3NasaMars"
    api_key_param_name = "api_key"
    credential_location = "QUERY_PARAMETER"

# Unique target name each run to avoid collisions
targetname = f"{target_base}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
# ---------------------------------------


def sanitize_spec_for_provider(spec: dict, param_name: str, credential_location: str) -> dict:
    """
    Remove any OpenAPI parameter that duplicates the credential provider injection.
    credential_location: "QUERY_PARAMETER" -> remove from 'in': 'query'
                        "HEADER"           -> remove from 'in': 'header'
    """
    want_in = "query" if credential_location == "QUERY_PARAMETER" else "header"

    # Remove operation-level parameters that conflict
    for _, methods in spec.get("paths", {}).items():
        if not isinstance(methods, dict):
            continue
        for _, op in list(methods.items()):
            if not isinstance(op, dict):
                continue
            params = op.get("parameters", [])
            if not isinstance(params, list):
                continue
            new_params = [
                p for p in params
                if not (isinstance(p, dict)
                        and p.get("name") == param_name
                        and p.get("in") == want_in)
            ]
            if new_params != params:
                op["parameters"] = new_params

    # Remove from components.parameters if present
    comps = spec.get("components", {})
    if "parameters" in comps and isinstance(comps["parameters"], dict):
        comps["parameters"] = {
            k: v for k, v in comps["parameters"].items()
            if not (isinstance(v, dict)
                    and v.get("name") == param_name
                    and v.get("in") == want_in)
        }
    return spec


def create_or_reuse_gateway(gw_client, name, role_arn, authorizer_config):
    """
    Try to create the gateway with 'name'.
    On Conflict:
      - If GATEWAY_ID env is set, reuse that gateway.
      - Else create a new gateway with a timestamp suffix.
    Returns (gateway_id, gateway_url).
    """
    try:
        resp = gw_client.create_gateway(
            name=name,
            roleArn=role_arn,
            protocolType="MCP",
            authorizerType="CUSTOM_JWT",
            authorizerConfiguration=authorizer_config,
            description="AgentCore Gateway with OpenAPI target",
        )
        return resp["gatewayId"], resp["gatewayUrl"]
    except ClientError as e:
        code = e.response["Error"].get("Code", "")
        if code != "ConflictException":
            raise

    # Conflict: name already exists
    if EXISTING_GATEWAY_ID:
        desc = gw_client.get_gateway(gatewayIdentifier=EXISTING_GATEWAY_ID)
        return desc["gatewayId"], desc["gatewayUrl"]

    # No known ID; create a new gateway with a unique name
    unique_name = f"{name}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    resp = gw_client.create_gateway(
        name=unique_name,
        roleArn=role_arn,
        protocolType="MCP",
        authorizerType="CUSTOM_JWT",
        authorizerConfiguration=authorizer_config,
        description="AgentCore Gateway with OpenAPI target (unique name)",
    )
    return resp["gatewayId"], resp["gatewayUrl"]


def get_or_create_api_key_provider(acps, name, api_key, account_id: str, region: str):
    """
    Create the API key provider. If it already exists:
      - compute its ARN from name/account/region
      - update its key by NAME (API requires 'name' for update)
      - return the computed ARN
    ARN format:
      arn:aws:bedrock-agentcore:{region}:{account}:token-vault/default/apikeycredentialprovider/{name}
    """
    # Try create first
    try:
        resp = acps.create_api_key_credential_provider(name=name, apiKey=api_key)
        return resp["credentialProviderArn"]
    except ClientError as e:
        code = e.response["Error"].get("Code", "")
        if code not in ("ConflictException", "ValidationException"):
            raise

    # Already exists -> update by NAME and return the computed ARN
    acps.update_api_key_credential_provider(name=name, apiKey=api_key)
    computed_arn = f"arn:aws:bedrock-agentcore:{region}:{account_id}:token-vault/default/apikeycredentialprovider/{name}"
    return computed_arn




def main():
    print("Region:", REGION)

    # IAM role
    print("Creating AgentCore Gateway IAM role...")
    role = utils.create_agentcore_gateway_role("sample-lambdagateway")
    role_arn = role["Role"]["Arn"]
    print("AgentCore gateway role ARN:", role_arn)

    # Cognito inbound auth
    print("Creating or retrieving Cognito resources...")
    cognito = boto3.client("cognito-idp", region_name=REGION)
    user_pool_id = utils.get_or_create_user_pool(cognito, USER_POOL_NAME)
    print("User Pool ID:", user_pool_id)
    utils.get_or_create_resource_server(
        cognito, user_pool_id, RESOURCE_SERVER_ID, RESOURCE_SERVER_NAME,
        [
            {"ScopeName": "gateway:read", "ScopeDescription": "Read access"},
            {"ScopeName": "gateway:write", "ScopeDescription": "Write access"},
        ],
    )
    client_id, client_secret = utils.get_or_create_m2m_client(
        cognito, user_pool_id, CLIENT_NAME, RESOURCE_SERVER_ID
    )
    print("Client ID:", client_id)

    discovery_url = f"https://cognito-idp.{REGION}.amazonaws.com/{user_pool_id}/.well-known/openid-configuration"
    print("Cognito discovery URL:", discovery_url)

    # Gateway
    gwc = boto3.client("bedrock-agentcore-control", region_name=REGION)
    authorizer = {
        "customJWTAuthorizer": {
            "allowedClients": [client_id],
            "discoveryUrl": discovery_url,
        }
    }
    print("Creating (or reusing) Gateway...")
    gateway_id, gateway_url = create_or_reuse_gateway(gwc, BASE_GATEWAY_NAME, role_arn, authorizer)
    print("Gateway ID:", gateway_id)
    print("Gateway URL:", gateway_url)
    
     # Upload OpenAPI to S3 (with sanitize)
    print("Uploading OpenAPI spec to S3...")
    session = boto3.session.Session(region_name=REGION)
    s3 = session.client("s3")
    sts = session.client("sts")
    account_id = sts.get_caller_identity()["Account"]
    bucket = f"agentcore-gateway-{account_id}-{REGION}"

    # API key provider
    acps = boto3.client("bedrock-agentcore-control", region_name=REGION)
    print("Creating (or updating) API Key credential provider...")
    cp_arn = get_or_create_api_key_provider(acps, "NasaApiKeyProvider", NASA_API_KEY, account_id, REGION)

    print("Credential Provider ARN:", cp_arn)

   

    try:
        if REGION == "us-east-1":
            s3.create_bucket(Bucket=bucket)
        else:
            s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": REGION})
    except ClientError as e:
        code = e.response["Error"].get("Code", "")
        if code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            raise

    # Load, sanitize, write temp, upload
    import tempfile
    with open(file_path, "r", encoding="utf-8") as f:
        spec = json.load(f)
    spec = sanitize_spec_for_provider(spec, api_key_param_name, credential_location)

    tmp_path = os.path.join(tempfile.gettempdir(), f"_sanitized_{object_key}")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(spec, f, indent=2)

    with open(tmp_path, "rb") as f:
        s3.put_object(Bucket=bucket, Key=object_key, Body=f.read())

    openapi_s3_uri = f"s3://{bucket}/{object_key}"
    print("Uploaded sanitized OpenAPI to:", openapi_s3_uri)

        # Create target
    target_config = {
        "mcp": {
            "openApiSchema": {"s3": {"uri": openapi_s3_uri}}
        }
    }
    cred_cfg = [{
        "credentialProviderType": "API_KEY",
        "credentialProvider": {
            "apiKeyCredentialProvider": {
                "credentialParameterName": api_key_param_name,
                "providerArn": cp_arn,
                "credentialLocation": credential_location,
            }
        },
    }]

    print(f"Creating Gateway Target '{targetname}'...")
    t_resp = gwc.create_gateway_target(
        gatewayIdentifier=gateway_id,
        name=targetname,
        description=f"OpenAPI Target ({'APOD' if USE_APOD else 'InSight'})",
        targetConfiguration=target_config,
        credentialProviderConfigurations=cred_cfg,
    )

    # Be resilient to response shape; log the raw response for visibility
    print("CreateGatewayTarget raw response:", json.dumps(t_resp, indent=2, default=str))

    target_id = (
        t_resp.get("gatewayTargetId")
        or (t_resp.get("gatewayTarget") or {}).get("gatewayTargetId")
        or t_resp.get("targetId")
        or t_resp.get("id")
    )

    if target_id:
        print("Target created. ID:", target_id)
    else:
        # Some control-plane builds return no ID in create response; that's OK. The target name is unique per run.
        print("Target created (no ID returned). Using name:", targetname)

    print("\nSetup complete.")
    print("GatewayID:", gateway_id)
    print("GatewayURL:", gateway_url)
    print("TargetName:", targetname)
    print("Tip: set AGENTCORE_GATEWAY_URL to the URL above and run: python -m scripts.agent_demo")



if __name__ == "__main__":
    main()
