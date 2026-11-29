FROM python:3.12-slim
WORKDIR /app
COPY venom/ /app/venom/
WORKDIR /app/venom
ENV PORT=8000
EXPOSE 8000
CMD ["python", "venom_brain.py"]
