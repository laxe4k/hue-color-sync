FROM python:3.11-slim

WORKDIR /app

# Copie du code et des fichiers nécessaires
COPY . .

# Installation des dépendances
RUN pip install --no-cache-dir -r requirements.txt

CMD ["python", "main.py"]
