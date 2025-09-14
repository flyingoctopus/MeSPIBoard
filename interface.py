import json
import os
import logging
import subprocess
import time
import requests
from meshtastic.serial_interface import SerialInterface
from meshtastic.tcp_interface import TCPInterface
from pubsub import pub

CONFIG_FILE = "meshtastic_config.json"
LOG_FILE = "listener.log"

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, mode="w"),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

class SPIInterface:
    """SPI interface that manages meshtasticd daemon and uses TCP connection."""
    
    def __init__(self, config):
        self.config = config
        self.interface = None
        self.daemon_process = None
        self.daemon_host = config.get("daemon_host", "localhost")
        self.daemon_port = config.get("daemon_port", 4403)
        self.auto_start_daemon = config.get("auto_start_daemon", True)
    
    def start_daemon(self):
        """Start meshtasticd if not already running."""
        if not self.auto_start_daemon:
            return True
            
        try:
            # Check if daemon is already running
            result = subprocess.run(['pgrep', 'meshtasticd'], capture_output=True, text=True)
            if result.returncode == 0:
                logger.info("meshtasticd already running")
                return True
            
            logger.info("Starting meshtasticd daemon...")
            self.daemon_process = subprocess.Popen(
                ['meshtasticd', '--port', str(self.daemon_port)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            
            # Wait a moment for daemon to start
            time.sleep(2)
            return True
            
        except Exception as e:
            logger.error(f"Failed to start meshtasticd: {e}")
            return False
    
    def stop_daemon(self):
        """Stop meshtasticd if we started it."""
        if self.daemon_process:
            try:
                self.daemon_process.terminate()
                self.daemon_process.wait(timeout=5)
                logger.info("meshtasticd daemon stopped")
            except Exception as e:
                logger.error(f"Error stopping daemon: {e}")
    
    def connect(self):
        """Connect to meshtasticd via TCP."""
        if not self.start_daemon():
            return False
            
        try:
            logger.info(f"Connecting to meshtasticd at {self.daemon_host}:{self.daemon_port}")
            self.interface = TCPInterface(hostname=self.daemon_host, portNumber=self.daemon_port)
            logger.info("Successfully connected via SPI interface")
            return True
        except Exception as e:
            logger.error(f"Failed to connect to meshtasticd: {e}")
            return False
    
    def close(self):
        """Close the TCP connection and stop daemon if needed."""
        if self.interface:
            self.interface.close()
            self.interface = None
        self.stop_daemon()
    
    def sendText(self, text, destinationId):
        """Send text message via the interface."""
        if self.interface:
            return self.interface.sendText(text, destinationId=destinationId)
        return False

class InterfaceFactory:
    """Factory class to create appropriate interface based on configuration."""
    
    @staticmethod
    def create_interface(config):
        """Create interface based on configuration type."""
        interface_type = config.get("interface_type", "serial")
        
        if interface_type == "spi":
            spi_config = config.get("spi_config", {})
            return SPIInterface(spi_config)
        else:
            # Default to serial interface
            device_path = config.get("device_path")
            return SerialInterface(devPath=device_path)

class Interface:
    def __init__(self):
        self.interface = None
        self.handle_message = None  # Callback for message handling

    def load_config(self):
        """Load the configuration from the configuration file."""
        if not os.path.exists(CONFIG_FILE):
            logger.error(f"Configuration file '{CONFIG_FILE}' not found. Please run setup.py to create it.")
            return None

        try:
            with open(CONFIG_FILE, "r") as config_file:
                config = json.load(config_file)
                logger.info(f"Loaded configuration: {config.get('interface_type', 'serial')} interface")
                return config
        except Exception as e:
            logger.error(f"Error reading configuration file '{CONFIG_FILE}': {e}")
            return None

    def connect(self):
        """Attempt to connect to the Meshtastic device."""
        config = self.load_config()
        if not config:
            logger.error("Configuration could not be loaded. Exiting...")
            return

        try:
            # Use factory to create appropriate interface
            self.interface = InterfaceFactory.create_interface(config)
            
            # For SPI interface, need to call connect method
            if hasattr(self.interface, 'connect'):
                if not self.interface.connect():
                    logger.error("Failed to connect via SPI interface")
                    self.interface = None
                    return
            
            logger.info(f"Successfully connected to Meshtastic device via {config.get('interface_type', 'serial')} interface")
            pub.subscribe(self.on_receive, "meshtastic.receive")
        except Exception as e:
            logger.error(f"Failed to connect to Meshtastic device: {e}")
            self.interface = None

    def disconnect(self):
        """Safely disconnect the Meshtastic device."""
        if self.interface:
            try:
                logger.info("Disconnecting Meshtastic device...")
                self.interface.close()
                logger.info("Disconnected successfully.")
            except Exception as e:
                logger.error(f"Error during disconnection: {e}")
            finally:
                self.interface = None

    def on_receive(self, packet, interface):
        """Handle incoming messages and telemetry data."""
        try:
            decoded = packet.get("decoded", {})
            text = decoded.get("text", None)
            sender = packet.get("fromId", None)

            # Handle standard text messages
            if text and sender:
                logger.info(f"Message received from {sender}: {text}")
                if self.handle_message:
                    response = self.handle_message(sender, text)
                    if response:
                        self.send_message(sender, response)

            # Handle telemetry data
            position = packet.get("position", None)
            if position:
                latitude = position.get("latitude", None)
                longitude = position.get("longitude", None)
                altitude = position.get("altitude", None)
                time = position.get("time", None)

                if latitude and longitude:
                    logger.info(f"Telemetry received from {sender}: Latitude: {latitude}, Longitude: {longitude}")
                    self.log_telemetry(sender, latitude, longitude, altitude, time)

                if altitude:
                    logger.info(f"Altitude: {altitude} meters")
                if time:
                    logger.info(f"Timestamp: {time}")
            else:
                logger.debug("Received invalid or incomplete packet.")
        except Exception as e:
            logger.error(f"Error processing received message: {e}")

    def send_message(self, user_id, message):
        """Send a message back to the user."""
        try:
            destination = int(user_id.lstrip("!"), 16)  # Remove `!` and convert to int
            self.interface.sendText(message, destinationId=destination)
            logger.info(f"Sent message to {user_id}: {message}")
        except Exception as e:
            logger.error(f"Failed to send message to {user_id}: {e}")

    def log_telemetry(self, sender, latitude, longitude, altitude, timestamp):
        """Log telemetry data to a CSV file."""
        try:
            with open("telemetry_log.csv", "a") as log_file:
                log_file.write(f"{sender},{latitude},{longitude},{altitude},{timestamp}\n")
            logger.info("Telemetry data logged successfully.")
        except Exception as e:
            logger.error(f"Error logging telemetry data: {e}")

    def run(self):
        """Run the interface."""
        try:
            self.connect()
            if not self.interface:
                logger.error("Could not connect to the Meshtastic device. Exiting...")
                return

            logger.info("Listening for messages... Press Ctrl+C to exit.")
            while self.interface:  # Continue listening while connected
                time.sleep(0.01)  # Prevent high CPU usage
        except Exception as e:
            logger.warning(f"Connection lost: {e}")
        except KeyboardInterrupt:
            logger.info("Shutting down on Ctrl+C...")
        finally:
            self.disconnect()
            logger.info("Interface stopped.")

if __name__ == "__main__":
    interface = Interface()
    interface.run()

