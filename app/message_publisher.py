import json
import logging
import sys
import redis
import time
import base64
from email.utils import parseaddr

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)

logger = logging.getLogger('message_publisher')

class MessagePublisher:
    def __init__(self, redis_host='redis', redis_port=6379, max_retries=30, retry_interval=2):
        self.redis_host = redis_host
        self.redis_port = redis_port
        self.redis_client = None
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

    def publish(self, message):
        if not self.redis_client:
            if not self.connect():
                return False

        try:
            # Convert email Message object to serializable dictionary
            email_data = {
                'from': parseaddr(message.get('From', ''))[1],  # Extract email from "Name <email>" format
                'to': parseaddr(message.get('To', ''))[1],
                'subject': message.get('Subject', ''),
                'date': message.get('Date', ''),
                'content_type': message.get('Content-Type', ''),
                'body_text': '',
                'body_html': '',
                'attachments': []
            }

            # Handle message parts
            if message.is_multipart():
                for part in message.walk():
                    content_type = part.get_content_type()
                    if content_type == 'text/plain':
                        email_data['body_text'] = part.get_payload(decode=True).decode('utf-8', errors='replace')
                    elif content_type == 'text/html':
                        email_data['body_html'] = part.get_payload(decode=True).decode('utf-8', errors='replace')
                    # Handle attachments
                    elif part.get_filename():
                        attachment = {
                            'filename': part.get_filename(),
                            'content_type': part.get_content_type(),
                            'content': base64.b64encode(part.get_payload(decode=True)).decode('utf-8')
                        }
                        email_data['attachments'].append(attachment)
            else:
                # Handle single part message
                content_type = message.get_content_type()
                if content_type == 'text/plain':
                    email_data['body_text'] = message.get_payload(decode=True).decode('utf-8', errors='replace')
                elif content_type == 'text/html':
                    email_data['body_html'] = message.get_payload(decode=True).decode('utf-8', errors='replace')

            json_data = json.dumps(email_data)
            self.redis_client.publish('incoming_emails', json_data)
            
            logger.info(f"Published email message: {email_data['subject']} with {len(email_data['attachments'])} attachments")
            return True

        except Exception as e:
            logger.error(f"Error publishing message: {e}")
            return False

    def close(self):
        if self.redis_client:
            self.redis_client.close()
            logger.info("Redis connection closed")

