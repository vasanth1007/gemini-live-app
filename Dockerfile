FROM nginx:alpine

# Install Python 3, pip and build dependencies
RUN apk add --no-cache python3 py3-pip supervisor gcc python3-dev musl-dev linux-headers

# Set working directory
WORKDIR /app

# Copy and install Python dependencies first (for better caching)
COPY backend/requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages -r /app/requirements.txt || \
    pip3 install --no-cache-dir --break-system-packages websockets==12.0

# Copy backend code
COPY backend/main.py /app/main.py

# Copy frontend
COPY frontend/. /usr/share/nginx/html

# Copy configuration files
COPY supervisord.conf /etc/supervisor/supervisord.conf
COPY nginx.conf /etc/nginx/nginx.conf

# Create directories for RAG
RUN mkdir -p /app/downloads /app/storage && \
    chmod -R 777 /app/downloads /app/storage

EXPOSE 8000

CMD ["/usr/bin/supervisord", "-c", "/etc/supervisor/supervisord.conf"]