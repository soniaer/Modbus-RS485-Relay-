# Relay Control GUI

A modern **PyQt5-based Modbus RTU Relay Controller** for Windows that allows easy control of 1–4 relay Modbus RTU boards over an RS485 serial connection.

---
<img width="960" height="1280" alt="4 channel relay board digitalmonk biz" src="https://github.com/user-attachments/assets/4ea804e4-884c-4ba8-bcba-53dce4ed934d" />

## Features

* Modern dark-themed PyQt5 interface
* Control 1 to 4 Modbus relays
* Individual relay ON/OFF control
* Global ALL ON / ALL OFF buttons
* Automatic COM port detection
* Configurable:

  * COM Port
  * Baud Rate
  * Modbus Slave Address
  * Number of Relays
* Transaction log
* TX/RX packet monitoring
* CRC16 verification
* Serial communication in background thread
* Windows 11 dark title bar support
* Custom relay icon
* Built-in usage/help dialog

---

## Hardware Required

* Windows PC
* USB to RS485 Adapter
* Modbus RTU Relay Board (1–4 Channel)
* RS485 Wiring
* Relay Power Supply (12V depending on board)

---

## Software Requirements

* Python 3.9+
* PyQt5
* pyserial

Install dependencies:

```bash
pip install PyQt5 pyserial
```

---

## Supported Modbus Function

This software uses:

```
Function Code : 0x05
Write Single Coil
```

Frame Format

```
[Slave Address]
[Function Code]
[Coil Address High]
[Coil Address Low]
[Value High]
[Value Low]
[CRC Low]
[CRC High]
```

Relay Values

```
ON  = 0xFF00

OFF = 0x0000
```

CRC

```
Modbus CRC16
Polynomial : 0xA001
Initial Value : 0xFFFF
```

---

## Interface

The application includes

* COM Port Selection
* Baud Rate Selection
* Slave Address Selection
* Relay Quantity Selection
* Connect / Disconnect
* Relay Buttons
* Global Control
* Transaction Log
* Status Bar

---

## Communication Flow

```
PC
 │
 │ USB
 │
USB-RS485 Converter
 │
 │ RS485
 │
Modbus Relay Board
 │
 ├── Relay 1
 ├── Relay 2
 ├── Relay 3
 ├── ...
 └── Relay 4
```

---

## How to Use

1. Connect the USB-RS485 adapter.
2. Connect the relay board.
3. Select the COM port.
4. Select the correct baud rate.
5. Set the Modbus slave address.
6. Select the number of relays.
7. Click **CONNECT**.
8. Click any relay to toggle ON/OFF.
9. Use **ALL ON** or **ALL OFF** for global control.
10. Monitor TX/RX packets in the transaction log.

---

## Tested With

* Windows 10
* Windows 11
* USB-RS485 Adapters
* Modbus RTU Relay Modules (1–4 Channel)
* Python 3.x
* PyQt5

---

## License

This project is released under the MIT License.

---

This README is based on the uploaded source code, which implements a PyQt5 Modbus RTU relay controller with CRC handling, a background serial worker, relay widgets, logging, and an information dialog.   


Buy link : https://www.amazon.com/JESSINIE-Anti-Reverse-Protection-Industrial-Automation/dp/B0F1C7YCKX/ref=sr_1_1

