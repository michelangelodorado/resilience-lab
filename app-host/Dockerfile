FROM python:3.12-slim
WORKDIR /app
COPY bankapp.py .
# 12 member ports (8101-8103, 8111-8113, 8201-8203, 8211-8213) and the control API (9000).
# Run with --network host so they appear directly on the VM's IP.
CMD ["python3", "-u", "bankapp.py"]
