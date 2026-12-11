# GitHub repositories for [TMF8829](https://ams-osram.com/tmf8829)
https://github.com/orgs/ams-OSRAM/repositories?q=tmf8829

## [tmf8829_driver_arduino](https://github.com/ams-OSRAM/tmf8829_driver_arduino)
This is a universal Arduino driver to show the capabilities of the time-of-flight device TMF8829.
C driver which can be used for porting to any other platform.

## [tmf8829_driver_python](https://github.com/ams-OSRAM/tmf8829_driver_python)
Python libraries, tools, and tests to interact with the ams OSRAM TMF8829 devices. Can be executed on the PC and interfaces
directly to the [TMF8829_EVM_EB_SHIELD](https://ams-osram.com/products/boards-kits-accessories/kits/ams-tmf8829-evm-eb-shield-evaluation-kit).

### Raw data logging
Logging of raw data for TMF8829_EVM_DB_DEMO and TMF8829_EVM_EB_SHIELD is using a [ZMQ](https://zeromq.org/) server/client concept - these sources can be found in https://github.com/ams-OSRAM/tmf8829_driver_python/tree/main/tmf8829/zeromq

For TMF8829_EVM_DB_DEMO, the ZMQ server is running already on the Raspberry Pi Zero and [tmf8829_zeromq_client.py](https://github.com/ams-OSRAM/tmf8829_driver_python/blob/main/tmf8829/zeromq/tmf8829_zeromq_client.py) can be used to capture raw data.<br>
For TMF8829_EVM_EB_SHIELD, the ZMQ server [tmf8829_zeromq_server.py](https://github.com/ams-OSRAM/tmf8829_driver_python/blob/main/tmf8829/zeromq/tmf8829_zeromq_server.py) respectively 
[tmf8829_zeromq_server_arduino.py](https://github.com/ams-OSRAM/tmf8829_driver_python/blob/main/tmf8829/zeromq/tmf8829_zeromq_server_arduino.py)
shall be started on the PC; then the [tmf8829_zeromq_client.py](https://github.com/ams-OSRAM/tmf8829_driver_python/blob/main/tmf8829/zeromq/tmf8829_zeromq_client.py) can be used to log raw data.

In both cases, the EVM GUI TMF8829_EvalSW_xxx.exe from [TMF8829 webpage](https://ams-osram.com/tmf8829) can visualize the information from the TMF8829.  
An immediately executable ZMQ server and client, without the need to install Python, is available there in 
TMF8829_Driver_ZMQ_Server_Client_EXE_xxx.zip respectively TMF8829_Driver_Arduino_EXE_xxx.exe.

## [tmf8829_driver_linux](https://github.com/ams-OSRAM/tmf8829_driver_linux)
Linux Reference Driver which uses the Sysfs interface.
This is the driver which is running on the Raspberry Pi Zero as it is used for the 
[TMF8829_EVM_DB_DEMO](https://ams-osram.com/products/boards-kits-accessories/kits/ams-tmf8829-evm-db-demo-evaluation-kit)

## [tmf8829_descattering_filter](https://github.com/ams-OSRAM/tmf8829_driver_descattering_filter)
Filter implementation for avoid ghosting or de-scattering artifacts.
