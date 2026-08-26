#412: Refund worker heartbeat flapping under load

State: closed

The refund worker heartbeat flaps whenever the refund queue depth exceeds
500. We increased the heartbeat timeout to 30 seconds and the flapping
stopped. The refund queue is named refund-queue-01.
