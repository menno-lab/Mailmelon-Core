import asyncio
import logging
from aiosmtpd.controller import Controller
import email
import socket
import sys
import dkim
from message_publisher import MessagePublisher
import os

MAX_EMAIL_SIZE = int(os.getenv('MAX_EMAIL_SIZE_MB', '10')) * 1024 * 1024

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)

logger = logging.getLogger('email_server')
  
class EmailHandler:
    async def handle_RCPT(self, server, session, envelope, address, rcpt_options): 
        envelope.rcpt_tos.append(address)
        return '250 OK'
 
    async def handle_DATA(self, server, session, envelope):
        email_size = len(envelope.content)
        if email_size > MAX_EMAIL_SIZE:
            logger.warning(f"Rejected email of size {email_size} bytes (exceeds {MAX_EMAIL_SIZE} bytes limit)")
            return '552 Message size exceeds fixed maximum message size'

        mail_from = envelope.mail_from
        rcpt_tos = envelope.rcpt_tos
        
        # Get raw email content for DKIM verification
        raw_email = envelope.content
        
        skip_dkim = os.getenv('SKIP_DKIM_VERIFICATION', '').lower() in ['1', 'true', 'yes']
        if not skip_dkim:
            # Verify DKIM signature if present
            try:
                # dkim.verify returns True if signature is valid, False if invalid
                dkim_valid = dkim.verify(raw_email)
                if dkim_valid:
                    logger.info("DKIM signature verification: PASSED")
                else:
                    logger.warning(f"DKIM signature verification failed for email from {mail_from}")
                    return '550 DKIM signature verification failed' 
            except dkim.DKIMException as e:
                if "no signature" in str(e).lower():
                    logger.info("No DKIM signature present - continuing without verification")
                else:
                    logger.warning(f"DKIM verification error: {str(e)}")
                    return '550 DKIM verification error'
            except Exception as e:
                logger.warning(f"DKIM verification error: {str(e)}")
                return '550 DKIM verification error'
        else:
            logger.info("Skipping DKIM verification due to SKIP_DKIM_VERIFICATION env var.")
        
        # Decode and parse the email message
        data = envelope.content.decode('utf8', errors='replace')
        message = email.message_from_string(data)

        # Publish the email to Redis
        message_publisher = MessagePublisher()
        message_publisher.publish(message)
        
        logger.info(f"Received email from: {mail_from}")
        logger.info(f"Recipient(s): {', '.join(rcpt_tos)}")
        logger.info(f"Subject: {message.get('Subject', 'No Subject')}")
        
        # Log all emails - they're already filtered by the RCPT handler
        logger.info("Email received:")
        logger.info("=" * 50)
        logger.info(f"From: {mail_from}")
        logger.info(f"To: {', '.join(rcpt_tos)}")
        logger.info(f"Subject: {message.get('Subject', 'No Subject')}")
        
        # Handle different message parts
        if message.is_multipart():
            for part in message.walk():
                content_type = part.get_content_type()
                if content_type == 'text/plain':
                    logger.info("Body (text/plain):")
                    logger.info(part.get_payload(decode=True).decode('utf-8', errors='replace'))
                elif content_type == 'text/html':
                    logger.info("Body (text/html available but not displayed)")
        else:
            logger.info("Body:")
            logger.info(message.get_payload(decode=True).decode('utf-8', errors='replace'))
        
        logger.info("=" * 50)
        
        return '250 Message accepted for delivery'

async def start_smtp_server():
    handler = EmailHandler()
    
    hostname = socket.gethostname()
    logger.info(f"Hostname: {hostname}")
    
    controller = Controller(
        handler, 
        hostname='0.0.0.0',
        port=25,
        server_hostname=hostname,
        server_kwargs={
            'enable_SMTPUTF8': True,
            'hostname': hostname,
        }
    )
    controller.start()
    logger.info("SMTP server started on port 25")
    
    while True:
        await asyncio.sleep(3600)

if __name__ == "__main__":
    try:
        asyncio.run(start_smtp_server())
    except KeyboardInterrupt:
        logger.info("Server shutting down")
    except Exception as e:
        logger.error(f"Error: {e}") 