# --- Stage 1: Build frontend ---
# Official Docker images through the ECR Public mirror: Docker Hub rate-limits
# anonymous pulls, and GitHub's shared runners hit that limit (429).
FROM public.ecr.aws/docker/library/node:20-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
COPY frontend/ .
# The rules the charts here share with those of a report.
COPY src/havn/engine/report_charts/rules.json ../src/havn/engine/report_charts/rules.json
RUN npm run build

# --- Stage 2: Python runtime ---
FROM public.ecr.aws/docker/library/python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE hatch_build.py mkdocs.yml ./
COPY src/ src/
# The in-app wiki: hatch_build.py puts docs/ in the installed package.
COPY docs/ docs/
COPY --from=frontend /build/frontend/dist /app/frontend/dist

RUN pip install --no-cache-dir .

# pdftoppm draws the pages of a PDF an export made, so that a phone can show them.
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils && rm -rf /var/lib/apt/lists/*

RUN useradd -m -s /bin/bash havn && chown havn:havn /app
USER havn

WORKDIR /project

# havn answers on the computer it runs on and nowhere else: run with --network host.
ENTRYPOINT ["havn"]
CMD ["serve"]
