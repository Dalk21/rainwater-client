# Rainwater Encoder Client
This repo contains the source code for the new Rainwater Encoder that uses an MQTT backend.

For development, I'd recommend disabling the auto updater as that may try to force an update from the server (this should be a config option, haven't implemented it.)

The included batch scripts are used for building with pyinstaller. Updates have to be uploaded to the server and the client will receive them.

You will need to receive authorization to the production server, including an API Key and the URL to the server to connect.

## Bugs
Put any bugs you notice here, we'll work on them:
* Client can randomly stop receiving data
* Client can randomly crash at times
* Auto updater can fail sometimes

## Contributers
* @dalk21
