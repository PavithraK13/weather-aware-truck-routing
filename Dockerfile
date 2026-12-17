FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/ .
RUN npm install && npm run build
FROM python:3.12-slim
WORKDIR /app/backend
COPY backend/ .
RUN pip install -r requirements.txt
COPY --from=ui /ui/dist /app/frontend/dist
CMD gunicorn config.wsgi -b 0.0.0.0:${PORT:-8000} --timeout 120
