import json
import logging
import os
import subprocess
import serial.tools.list_ports
from meshtastic.serial_interface import SerialInterface

CONFIG_FILE = "meshtastic_config.json"

logging.basicConfig(
    level=logging.INFO,  # Set to INFO for less verbose output
    format="%(asctime)s [%(levelname)s] %(message)s",
)

logger = logging.getLogger(__name__)

def check_spi_hardware():
    """Check if SPI LoRa hardware (MeshAdv v1.1) is present."""
    logger.info("Checking for SPI LoRa hardware...")
    
    # Check if SPI is enabled
    if not os.path.exists('/dev/spidev0.0'):
        logger.info("SPI not enabled or no SPI device found")
        return False
    
    # Check for LoRa hat indicators
    try:
        # Check if meshtasticd is available
        result = subprocess.run(['which', 'meshtasticd'], capture_output=True, text=True)
        if result.returncode != 0:
            logger.info("meshtasticd not found - SPI support requires meshtasticd daemon")
            return False
        
        # Additional hardware checks could go here
        logger.info("SPI hardware detected with meshtasticd available")
        return True
        
    except Exception as e:
        logger.info(f"Error checking SPI hardware: {e}")
        return False

def find_meshtastic_device():
    """Search for the Meshtastic device among available serial ports."""
    logger.info("Scanning for Meshtastic device...")
    ports = serial.tools.list_ports.comports()
    if not ports:
        logger.warning("No serial ports found on this system.")
        return None

    logger.info(f"Found {len(ports)} serial ports.")
    for port in ports:
        logger.info(f"Testing port: {port.device} ({port.description})")
        try:
            # Attempt to initialize the Meshtastic interface
            interface = SerialInterface(devPath=port.device)
            logger.info(f"Meshtastic device detected on {port.device}")
            interface.close()
            return port.device
        except Exception as e:
            logger.info(f"Port {port.device} is not a Meshtastic device: {e}")

    logger.error("No Meshtastic device found. Please check the connection and try again.")
    return None

def create_config_file(interface_type, device_path=None):
    """Create the configuration file with the detected interface type and path."""
    logger.info(f"Creating configuration file '{CONFIG_FILE}'...")
    
    config_data = {
        "interface_type": interface_type
    }
    
    if interface_type == "serial" and device_path:
        config_data["device_path"] = device_path
    elif interface_type == "spi":
        config_data["spi_config"] = {
            "daemon_host": "localhost",
            "daemon_port": 4403,
            "auto_start_daemon": True
        }
    
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(config_data, f, indent=4)
        logger.info(f"Configuration file created successfully at {CONFIG_FILE}")
    except Exception as e:
        logger.error(f"Failed to create configuration file: {e}")

def main():
    logger.info("Starting Meshtastic setup script...")
    
    # First check for SPI hardware
    if check_spi_hardware():
        logger.info("SPI LoRa hardware detected")
        create_config_file("spi")
        logger.info("Setup completed successfully! Configured for SPI interface.")
    else:
        # Fallback to serial detection
        device_path = find_meshtastic_device()
        if device_path:
            logger.info(f"Serial Meshtastic device found: {device_path}")
            create_config_file("serial", device_path)
            logger.info("Setup completed successfully! Configured for serial interface.")
        else:
            logger.error("Setup failed: No Meshtastic device detected (SPI or Serial).")

if __name__ == "__main__":
    main()
