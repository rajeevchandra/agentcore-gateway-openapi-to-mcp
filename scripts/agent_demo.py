import os
import logging
import utils

REGION = os.environ.get("AWS_DEFAULT_REGION", os.environ.get("AWS_REGION", "us-east-1"))
USER_POOL_NAME = "sample-agentcore-gateway-pool"
RESOURCE_SERVER_ID = "sample-agentcore-gateway-id"
CLIENT_NAME = "sample-agentcore-gateway-client"

# Fetch values you printed during setup if you saved them, or paste them here:
GATEWAY_URL = os.environ.get("AGENTCORE_GATEWAY_URL", "")  # e.g., https://abc123.execute-api.REGION.amazonaws.com/mcp
if not GATEWAY_URL:
    print("Set AGENTCORE_GATEWAY_URL env var or paste the URL into GATEWAY_URL.")
    # You can also query via boto3 list_gateways if your account supports it.
    # Exiting early is fine for demo purposes.
    exit(0)

# Get token from Cognito using client credentials
from boto3 import client as _aws_client
cognito = _aws_client("cognito-idp", region_name=REGION)

# We need the user pool id; in a real setup, persist it after creation.
# This demo assumes you used the same names from gateway_setup.py
# Get user pool id by name (utils helper already searches list_user_pools)
user_pool_id = utils.get_or_create_user_pool(cognito, USER_POOL_NAME)

# We also need the app client id/secret
client_id, client_secret = utils.get_or_create_m2m_client(cognito, user_pool_id, CLIENT_NAME, RESOURCE_SERVER_ID)
scope = f"{RESOURCE_SERVER_ID}/gateway:read {RESOURCE_SERVER_ID}/gateway:write"
token_response = utils.get_token(user_pool_id, client_id, client_secret, scope, REGION)
access_token = token_response["access_token"]

# Try to import Strands + MCP. If not installed, print instructions.
try:
    from strands.models import BedrockModel
    from mcp.client.streamable_http import streamablehttp_client
    from strands.tools.mcp.mcp_client import MCPClient
    from strands import Agent
except Exception as e:
    print("Strands/MCP libraries not installed or import failed.")
    print("Install your internal Strands + MCP SDKs, or adapt this to any MCP client able to call ListTools/InvokeTool.")
    print("Error:", e)
    exit(0)

def create_streamable_http_transport():
    return streamablehttp_client(GATEWAY_URL, headers={"Authorization": f"Bearer {access_token}"})

logging.getLogger("strands").setLevel(logging.INFO)
logging.basicConfig(format="%(levelname)s | %(name)s | %(message)s")

with MCPClient(create_streamable_http_transport) as client:
    tools = client.list_tools_sync()
    print("Tools discovered:", [t["name"] for t in tools])

    model = BedrockModel(model_id="us.amazon.nova-pro-v1:0", temperature=0.7)
    agent = Agent(model=model, tools=tools)

    # Let the LLM enumerate tools
    agent("List available tools.")
    # Ask something Mars-related (LLM may choose a tool)
    agent("What is the latest available Mars weather info?")

    # Or call a specific tool directly if you know the name/operationId
    # For the InSight spec included here, operationId is getInsightWeather
    # Tool name is generally <target>___<operationId>
    targetname = "DemoOpenAPITargetS3NasaMars"  # must match gateway_setup.py
    try:
        result = client.call_tool_sync(
            tool_use_id="get-insight-weather-1",
            name=targetname + "___getInsightWeather",
            arguments={"ver": "1.0", "feedtype": "json"}
        )
        print("Tool result:", result["content"][0]["text"])
    except Exception as e:
        print("Direct tool call failed (this is expected if the InSight API is down). Error:", e)
