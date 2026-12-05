# WyoParking

An AI-powered parking monitoring system designed to provide real-time parking space availability using surveillance cameras, computer vision, and distributed processing.

## 1. Overview

WyoParking is composed of two main modules:

### Web Application

The first module is a web application developed using Django. It allows organizations to register their cameras, configure parking lots, define individual parking spaces, and monitor their availability in real time.

The web application also provides a public interface where users can find nearby parking lots and check the availability of parking spaces.

A super administrator is responsible for approving organizations that request access to the platform and managing centralized processing permissions.

### Computer Vision Module

The second module is the computer vision agent (`yolo_parking_agent.py`), responsible for detecting vehicles, determining parking space occupancy, and sending this information to the Django application, where it is published for public users.

The agent uses YOLO for vehicle detection and geometric intersection between detected vehicles and predefined parking polygons to determine occupancy.

## 2. Distributed Processing Architecture

WyoParking was designed with distributed processing in mind. The Django application and the computer vision agents can run on different servers, allowing computationally intensive tasks to be separated from the web application.

Each organization can choose between two processing options:

- **Centralized processing:** Organizations can use the computational resources provided by WyoParking, subject to approval by the super administrator.
- **Independent processing:** Organizations can configure and run their own computer vision agent using their own computational infrastructure.

The second option was designed for organizations that do not want to publicly expose their camera streams. These organizations can process video streams within their private networks and send only parking occupancy information to the WyoParking web application.

## 3. Installation

### 3.1. Clone the repository

```bash
git clone https://github.com/roggerfquwyo/WyoParking.git
cd WyoParking
```

### 3.2. Install the web application

Create and activate a Python virtual environment:

```bash
python -m venv env_django
source env_django/bin/activate
```

Install the required dependencies:

```bash
pip install -r requirements_django.txt
```

### 3.3. Initialize the database

Apply the database migrations:

```bash
python manage.py migrate
```

Create a super administrator account:

```bash
python manage.py createsuperuser
```

### 3.4. Run the web application

```bash
python manage.py runserver 8000
```

The application will be available at:

```text
http://127.0.0.1:8000/
```

The port can be changed according to your requirements.

## 4. Computer Vision Module Installation

The computer vision module can be installed on the same machine as the web application or on a separate processing server.

### 4.1. Create a virtual environment

```bash
python -m venv env_agents
source env_agents/bin/activate
```

### 4.2. Install the required dependencies

```bash
pip install -r requirements_agents.txt
```

FFmpeg is also required for processing YouTube live streams. On Ubuntu, it can be installed using:

```bash
sudo apt install ffmpeg
```

### 4.3. Run the YOLO parking agent

The following command starts the agent responsible for detecting vehicles and determining parking space availability:

```bash
python agent/yolo_parking_agent.py \
    --base-url "http://127.0.0.1:8000" \
    --token TOKEN \
    --interval 10 \
    --device gpu \
    --gpu-batch-size 4 \
    --imgsz 1280 \
    --show-videos
```

The `--base-url` argument must point to the server where the Django application is deployed.

Replace `TOKEN` with a valid token generated through the web application.

The default vehicle detection model is `yolo26s.pt`.

### 4.4. Agent configuration

| Argument | Description | Default |
|---|---|---|
| `--base-url` | URL of the Django application | `http://127.0.0.1:8080` |
| `--token` | Authentication token | Required |
| `--interval` | Minimum time between processing cycles, in seconds | 3 |
| `--device` | Inference device (`cpu` or `gpu`) | `cpu` |
| `--gpu-batch-size` | Maximum GPU inference batch size | 4 |
| `--weights` | YOLO model weights | `yolo26s.pt` |
| `--imgsz` | YOLO inference image size | 960 |
| `--confidence` | Minimum vehicle detection confidence | 0.25 |
| `--overlap-threshold` | Minimum vehicle and parking polygon overlap | 0.25 |
| `--concurrency` | Maximum concurrent API updates | 8 |
| `--show-videos` | Display live camera streams and parking occupancy | Disabled |
| `--output-folder` | Directory for saving parking polygon image crops | Disabled |
| `--once` | Execute a single processing cycle and exit | Disabled |

GPU processing requires a CUDA-compatible PyTorch installation and a supported NVIDIA GPU.

## 5. Authentication and Processing Options

Processing agents authenticate with the Django application using bearer tokens. These tokens can be generated by either the super administrator or individual organizations.

### 5.1. Token generated by the super administrator

When a token is generated by the super administrator, parking occupancy processing can be performed using WyoParking's computational infrastructure.

Organizations must be granted centralized processing permissions by the super administrator and must explicitly accept this service.

In this configuration, camera streams must be accessible from the centralized processing server. Organizations do not need to run their own computer vision agents.

A single centralized agent can process cameras from multiple authorized organizations.

### 5.2. Token generated by an organization

When an organization generates its own token, it is responsible for running the computer vision agent on its own infrastructure.

This configuration is particularly useful for organizations using private surveillance cameras that are only accessible within their internal networks.

The agent processes the camera streams locally and sends parking occupancy information to the Django application.

An organization using its own processing token cannot simultaneously use centralized processing.

## 6. Supported Camera Streams

WyoParking supports the following types of live video sources:

- Public HTTP/HTTPS surveillance camera streams, including MJPEG streams.
- Private HTTP/HTTPS surveillance camera streams accessible from the processing agent's network.
- YouTube live video streams.

Private camera streams do not need to be publicly exposed when an organization runs its own processing agent. However, displaying those streams in the web interface requires the user's browser to have access to them.

## 7. Authors

- Roger Figueroa Quintero
- Imam Hussain

## 8. License

**Proprietary Software — Commercial License Required**

Copyright © 2026 Roger Figueroa Quintero and Imam Hussain. All rights reserved.

WyoParking is proprietary software. Public access to this repository does not grant permission to use, reproduce, modify, distribute, or deploy the software.

Commercial, institutional, and organizational use requires a separate paid license and prior written authorization from the copyright holders.

For licensing inquiries, please contact the authors.

Third-party libraries, frameworks, and model weights remain subject to their respective licenses.
