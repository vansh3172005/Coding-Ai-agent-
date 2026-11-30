# Use a tiny Linux version with Python
FROM python:3.10-alpine

# Set the working directory inside the container
WORKDIR /app

# Copy the workspace from your Windows machine to the container
# (This will be handled by the 'volume' during runtime)
VOLUME /app/workspace

# This keeps the container alive so we can send commands to it
CMD ["tail", "-f", "/dev/null"]