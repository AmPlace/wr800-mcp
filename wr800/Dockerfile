FROM python:3.11-slim

WORKDIR /app
COPY client.py bridge.py net_probe.py mqtt_publisher.py mcp_server.py ./

ENV WR800_HOST=192.168.100.1
ENV MCP_AUTH_TOKEN=""
EXPOSE 8081

CMD ["python3", "mcp_server.py", "--http", "--bind", "0.0.0.0", "--port", "8081"]
