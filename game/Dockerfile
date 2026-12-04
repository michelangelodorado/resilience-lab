FROM python:3.12-slim
WORKDIR /app
COPY scoreboard.py .
ENV SCOREBOARD_STORE=/data/scores.json
VOLUME /data
EXPOSE 8088
CMD ["python3", "scoreboard.py", "8088"]
