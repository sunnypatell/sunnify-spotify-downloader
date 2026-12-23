# gunicorn only finds this file in the folder it starts in

# a lookup mostly waits for spotify; other visitors and the health check get in meanwhile
threads = 8
# one request per connection, so the host's proxy never reuses one that is just closing
keepalive = 0
