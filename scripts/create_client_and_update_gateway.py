# scripts/create_client_and_update_gateway.py
import os, sys, boto3
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import utils  # reuses your helpers

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
GATEWAY_ID = os.environ.get("GATEWAY_ID")  # e.g., demogwopenapiapikeynasaoai-...-....
if not GATEWAY_ID:
    sys.exit("Set GATEWAY_ID to your printed gateway id before running.")

USER_POOL_NAME = "sample-agentcore-gateway-pool"
RESOURCE_SERVER_ID = "sample-agentcore-gateway-id"
CLIENT_BASENAME = os.environ.get("CLIENT_BASENAME", "agent-demo-client")

cognito = boto3.client("cognito-idp", region_name=REGION)
gwc = boto3.client("bedrock-agentcore-control", region_name=REGION)

# 1) Find the user pool id created earlier
user_pool_id = utils.get_or_create_user_pool(cognito, USER_POOL_NAME)

# 2) Create a fresh app client (client_credentials + secret)
client = cognito.create_user_pool_client(
    UserPoolId=user_pool_id,
    ClientName=CLIENT_BASENAME,
    GenerateSecret=True,
    AllowedOAuthFlows=["client_credentials"],
    AllowedOAuthScopes=[f"{RESOURCE_SERVER_ID}/gateway:read", f"{RESOURCE_SERVER_ID}/gateway:write"],
    AllowedOAuthFlowsUserPoolClient=True,
)
client_id = client["UserPoolClient"]["ClientId"]
client_secret = client["UserPoolClient"]["ClientSecret"]
print("NEW_CLIENT_ID=", client_id)
print("NEW_CLIENT_SECRET=", client_secret)

# 3) Fetch the current Gateway config
g = gwc.get_gateway(gatewayIdentifier=GATEWAY_ID)

# Extract required fields (update call requires all of these)
name = g["name"]
role_arn = g["roleArn"]
protocol_type = g["protocolType"]
authorizer_type = g["authorizerType"]
auth_cfg = g["authorizerConfiguration"]["customJWTAuthorizer"]

# 4) Add the new client to allowedClients
allowed = set(auth_cfg.get("allowedClients", []))
allowed.add(client_id)

# 5) Update the Gateway with full payload
gwc.update_gateway(
    gatewayIdentifier=GATEWAY_ID,
    name=name,
    roleArn=role_arn,
    protocolType=protocol_type,
    authorizerType=authorizer_type,
    authorizerConfiguration={
        "customJWTAuthorizer": {
            "allowedClients": sorted(allowed),
            "discoveryUrl": auth_cfg["discoveryUrl"],
        }
    },
)

print("Gateway updated. allowedClients now includes the new client.")
print("Next: set CLIENT_ID/CLIENT_SECRET env vars and run the demo.")
