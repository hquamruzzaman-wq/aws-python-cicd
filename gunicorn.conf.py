bind = "0.0.0.0:8080"
workers = 2
worker_class = "gthread"
threads = 4
timeout = 30
graceful_timeout = 25
keepalive = 5
accesslog = "-"
errorlog = "-"
capture_output = True
worker_tmp_dir = "/tmp"
# Never log query strings, credentials, or arbitrary request headers.
access_log_format = '{"event":"request","method":"%(m)s","status":"%(s)s","duration_us":"%(D)s"}'
