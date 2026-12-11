FROM python:3.11-slim

WORKDIR /app

# Install Node.js 22 (includes built-in node:sqlite + native TypeScript execution)
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies for Task 1 & Task 3
COPY task1-knowledge-brain/requirements.txt /app/task1-knowledge-brain/requirements.txt
COPY task3-meeting-to-scope/requirements.txt /app/task3-meeting-to-scope/requirements.txt
RUN pip install --no-cache-dir -r /app/task1-knowledge-brain/requirements.txt -r /app/task3-meeting-to-scope/requirements.txt

# Copy full application
COPY . /app

# Install & build Next.js UI
WORKDIR /app/ui
RUN npm install --no-audit --no-fund && npm run build

WORKDIR /app/task2-inbox-agent
RUN npm install --no-audit --no-fund

WORKDIR /app
ENV PORT=3000
ENV UI_PORT=3000
ENV NODE_ENV=production

EXPOSE 3000

CMD ["python", "start.py", "--prod"]
