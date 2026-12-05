FROM node:22-slim

WORKDIR /app
COPY server.mjs ./

# No npm install: the wrapper is stdlib-only on purpose.
EXPOSE 3210
CMD ["node", "server.mjs"]
