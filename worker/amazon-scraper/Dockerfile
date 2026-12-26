# syntax=docker/dockerfile:1
# Scraper upstream (omkarcloud/amazon-scraper, commit fijado en docker-compose.yml como contexto «upstream»)
# con nuestro parsers.py de barrido/vendor encima. 26/12/2026: el upstream tomaba «Includes $1.99 Amazon
# discount» (#promoMessaging) como precio de B0BC7B8H1J; el arreglo vive en barrido/vendor/amazon/parsers.py.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1

COPY --from=upstream requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

WORKDIR /app
COPY --from=upstream . /app
COPY barrido/vendor/amazon/parsers.py /app/amazon/parsers.py

EXPOSE 8000
CMD ["python", "run.py"]
