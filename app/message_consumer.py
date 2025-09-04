import json
import logging
import sys
import threading
import time
import traceback
import redis
from api_server import EmailSender

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)

logger = logging.getLogger('message_consumer')

class MessageConsumer:
    def __init__(self, redis_host='redis', redis_port=6379, max_retries=30, retry_interval=2):
        self.redis_host = redis_host
        self.redis_port = redis_port
        self.redis_client = None
        self.pubsub = None
        self.thread = None
        self.running = False
        self.max_retries = max_retries
        self.retry_interval = retry_interval

    def connect(self):
        retries = 0
        while retries < self.max_retries:
            try:
                logger.info(f"Attempting to connect to Redis (attempt {retries+1}/{self.max_retries})...")
                self.redis_client = redis.Redis(
                    host=self.redis_host, 
                    port=self.redis_port,
                    decode_responses=True,
                    socket_connect_timeout=5
                )
                # Check connection is working
                self.redis_client.ping()
                self.pubsub = self.redis_client.pubsub()
                self.pubsub.subscribe('email_queue')
                logger.info(f"Successfully connected to Redis at {self.redis_host}:{self.redis_port}")
                return True
            except redis.ConnectionError as e:
                retries += 1
                logger.warning(f"Redis connection error (attempt {retries}/{self.max_retries}): {e}")
                if retries < self.max_retries:
                    logger.info(f"Retrying in {self.retry_interval} seconds...")
                    time.sleep(self.retry_interval)
                else:
                    logger.error(f"Failed to connect to Redis after {self.max_retries} attempts")
                    return False
            except Exception as e:
                logger.error(f"Unexpected error connecting to Redis: {e}")
                return False
    
    def process_message(self, message):
        if message['type'] == 'message':
            try:
                data = json.loads(message['data'])
                message_data = data['message']
                message_id = message_data.get('messageId')
    
                logger.info(f"Processing email message ID: {message_id}")
                
                # Send email using the existing EmailSender class
                result = EmailSender.send_email(data)

                if result['success']:
                    logger.info(f"Successfully sent email: {message_data['from']} -> {message_data['to']} (ID: {message_id})")
                    # TODO: Update Redis with success status
                    
                else:
                    logger.error(f"Failed to send email: {message_data['from']} -> {message_data['to']} (ID: {message_id}): {result['error']}")
                    # TODO: Update Redis with failure status
                   
            except json.JSONDecodeError:
                logger.error(f"Invalid JSON in message: {message['data']}")
            except KeyError as e:
                logger.error(f"Missing required field in message: {e}")
            except Exception as e:
                traceback_str = traceback.format_exc()
                logger.error(f"Error processing message: {e}")
                logger.error(f"Error traceback: {traceback_str}")
                # TODO: Update Redis with error if we have a message ID
                try:
                    data = json.loads(message['data'])
                    logger.error(f"Error processing message: {data}")
                    message_id = data.get('message', {}).get('messageId')
                    if message_id:
                        # TODO: Update Redis with error
                        pass
                except:
                    pass  # If we can't even parse the message, just log the error
    
    def listen(self):
        logger.info("Starting to listen for messages...")
        self.running = True
        
        while self.running:
            try:
                message = self.pubsub.get_message(timeout=1.0)
                if message:
                    self.process_message(message)
                time.sleep(0.1)
            except redis.exceptions.ConnectionError as e:
                logger.error(f"Redis connection lost: {e}")
                if not self.connect():
                    logger.error("Failed to reconnect to Redis, will retry in 5 seconds")
                    time.sleep(5)
            except Exception as e:
                logger.error(f"Error in message loop: {e}")
                time.sleep(1)
    
    def start(self):
        if not self.connect():
            logger.error("Failed to start message consumer due to connection error")
            return False
        
        self.thread = threading.Thread(target=self.listen)
        self.thread.daemon = True
        self.thread.start()
        logger.info("Message consumer started in background thread")
        return True
    
    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join()
        if self.pubsub:
            self.pubsub.unsubscribe()
        if self.redis_client:
            self.redis_client.close()
        logger.info("Message consumer stopped") 