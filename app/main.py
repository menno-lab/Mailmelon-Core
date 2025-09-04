import asyncio
import logging
import sys
from email_server import start_smtp_server
from message_consumer import MessageConsumer

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)

logger = logging.getLogger('main')

async def main():
    # Start message consumer
    message_consumer = MessageConsumer()
    message_consumer.start()
    logger.info("Message consumer started")

    # Start SMTP server in the main thread
    logger.info("Starting SMTP server")
    await start_smtp_server()

if __name__ == "__main__": 
    try:
        logger.info("Starting Mail Melon email service")
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Mail Melon service shutting down")
    except Exception as e:
        logger.error(f"Error: {e}") 