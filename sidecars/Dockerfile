FROM python:3.12-slim

WORKDIR /app
COPY dashboard.py ./

# No dependencies on purpose: http.server and urllib are stdlib.
EXPOSE 3220
CMD ["python3", "dashboard.py"]
