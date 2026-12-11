FROM mcr.microsoft.com/playwright/python:v1.66.0-noble
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY core.py portal.py service.py recipients.py ./
COPY web ./web
RUN find /app -type d -exec chmod 755 {} + && find /app -type f -exec chmod 644 {} +
USER pwuser
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN python -c "import core, portal, service; from pathlib import Path; [p.read_bytes() for p in Path('/app/web').rglob('*') if p.is_file()]; print('Lectura del programa verificada como pwuser')"
CMD ["python", "service.py"]
