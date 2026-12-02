FROM python:3.12-slim

WORKDIR /app
COPY workstation_db.py session_mcp.py dashboard.py ./

# No dependencies on purpose: sqlite3 and http.server are stdlib. The image is the interpreter.
EXPOSE 3210 3220
CMD ["python3", "session_mcp.py"]
