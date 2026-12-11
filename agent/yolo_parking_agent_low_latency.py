#!/usr/bin/env python3
"""Detect WyoParking occupancy with YOLO and optionally save polygon-masked camera crops.

Requires aiohttp. Image saving additionally requires opencv-python and numpy.
"""
import argparse
import asyncio
import json
import os
import re
import sys
import multiprocessing as mp
import queue
import signal
import threading
import subprocess
import shutil
import select
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp


def safe_name(value):
    return (re.sub(r'[^a-zA-Z0-9_.-]+', '_', str(value)).strip('._')[:70] or 'unnamed')


async def api_json(session, method, url, **kwargs):
    async with session.request(method, url, **kwargs) as response:
        body = await response.text()
        if response.status >= 400:
            raise RuntimeError(f'HTTP {response.status} at {url}: {body[:300]}')
        try:
            return json.loads(body) if body else {}
        except json.JSONDecodeError as exc:
            raise RuntimeError(f'Invalid JSON from {url}') from exc


def is_youtube(url):
    return urlsplit(url).hostname in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be', 'www.youtu.be')


def stop_process(process):
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    if process.stdout is not None:
        process.stdout.close()


def youtube_frames(url, stop, pump):
    import numpy as np
    width, height = 1280, 720
    size = width * height * 3
    streamlink = ffmpeg = None
    try:
        streamlink = subprocess.Popen([
            'streamlink', '--hls-live-edge', '1',
            '--hls-segment-stream-data', '--stdout', url, '720p'
        ], stdout=subprocess.PIPE)
        ffmpeg = subprocess.Popen([
            'ffmpeg', '-loglevel', 'error',
            '-fflags', 'nobuffer', '-flags', 'low_delay',
            '-i', 'pipe:0', '-an',
            '-vf', f'scale={width}:{height}', '-pix_fmt', 'bgr24',
            '-f', 'rawvideo', 'pipe:1'
        ], stdin=streamlink.stdout, stdout=subprocess.PIPE, bufsize=0)
        streamlink.stdout.close()
        fd = ffmpeg.stdout.fileno()
        data = bytearray()
        deadline = time.monotonic() + 45
        while not stop.is_set():
            if time.monotonic() > deadline:
                raise RuntimeError('YouTube frame timeout')
            if not select.select([fd], [], [], 0.05)[0]:
                if not pump():
                    return
                continue
            chunk = os.read(fd, size - len(data))
            if not chunk:
                raise RuntimeError('YouTube stream interrupted')
            data.extend(chunk)
            if len(data) == size:
                yield np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3)
                data = bytearray()
                deadline = time.monotonic() + 30
    finally:
        stop_process(ffmpeg)
        stop_process(streamlink)


def camera_process(lot, inbox, stop, quit_all, show, output_folder, interval, request, frames_out, show_boxes=False):
    # Each child owns its GUI and decoder; requested frames go to the coordinator.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    import cv2
    import numpy as np
    cv2.setNumThreads(1)
    url = lot['camera_url'].strip()
    youtube = is_youtube(url)
    name = f"{lot.get('organization_name', '')} / Lot {lot['id']}: {lot.get('name', 'parking')}"
    if show:
        cv2.namedWindow(name, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
        cv2.resizeWindow(name, 800, 450)
    last_request = 0
    def pump(delay=1):
        nonlocal lot
        while True:
            try:
                lot = inbox.get_nowait()
            except queue.Empty:
                break
        if show and cv2.waitKey(delay) & 255 in (ord('q'), 27):
            quit_all.set()
        return not (stop.is_set() or quit_all.is_set())
    def present(frame, stamp=None):
        nonlocal last_request
        if not pump():
            return False
        # Only transfer one raw frame when the inference coordinator requests it.
        generation = request.value
        if generation != last_request:
            try:
                frames_out.put_nowait((generation, stamp if stamp is not None else time.monotonic(), frame.copy()))
                last_request = generation
            except queue.Full:
                pass
        if show:
            display = frame.copy()
            for area in lot.get('areas') or []:
                polygon = polygon_pixels(area, frame)
                if polygon is not None:
                    cv2.polylines(display, [polygon], True, (0,0,255) if area.get('occupied') else (0,255,0), 2)
            if show_boxes:
                h, w = frame.shape[:2]
                for x1, y1, x2, y2 in lot.get('_yolo_boxes', []):
                    cv2.rectangle(display,
                                  (round(x1 * (w-1)), round(y1 * (h-1))),
                                  (round(x2 * (w-1)), round(y2 * (h-1))),
                                  (0, 165, 255), 2)
            cv2.imshow(name, display)
        return pump(1)

    def run_youtube():
        # The decoder thread never calls GUI functions or waits for inference.
        capture_stop = threading.Event()
        condition = threading.Condition()
        latest = None
        finished = False
        failure = None

        def active():
            return not (capture_stop.is_set() or stop.is_set() or quit_all.is_set())

        def capture():
            nonlocal latest, finished, failure
            frames = youtube_frames(url, capture_stop, active)
            try:
                for frame in frames:
                    if not active():
                        break
                    with condition:
                        # Replace, never enqueue. Each decoded array owns its backing data.
                        latest = (time.monotonic(), frame)
                        condition.notify()
            except Exception as exc:
                failure = exc
            finally:
                frames.close()
                with condition:
                    finished = True
                    condition.notify_all()

        reader = threading.Thread(target=capture, daemon=True)
        reader.start()
        last_stamp = None
        try:
            while pump():
                with condition:
                    condition.wait_for(
                        lambda: finished or (latest is not None and latest[0] != last_stamp),
                        timeout=0.02)
                    if finished:
                        if failure is not None:
                            raise failure
                        return
                    packet = latest
                if packet is None or packet[0] == last_stamp:
                    continue
                stamp, frame = packet
                last_stamp = stamp
                if not present(frame, stamp):
                    return
        finally:
            capture_stop.set()
            reader.join()

    try:
        while pump():
            cap = None
            try:
                if youtube:
                    run_youtube()
                else:
                    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 10000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 10000])
                    if not cap.isOpened():
                        raise RuntimeError('Cannot open stream')
                    while pump():
                        ok, frame = cap.read()
                        if not ok or frame is None:
                            raise RuntimeError('Cannot read stream')
                        if not present(frame):
                            break
            except Exception as exc:
                print(f'Lot {lot["id"]}: {exc}', file=sys.stderr)
            finally:
                if cap is not None:
                    cap.release()
            until = time.monotonic() + 3
            while pump() and time.monotonic() < until:
                stop.wait(0.05)
    finally:
        if show:
            cv2.destroyAllWindows()


class Cameras:
    def __init__(self, show, output_folder, interval, show_boxes=False):
        self.ctx = mp.get_context('spawn')
        self.quit_all = self.ctx.Event()
        self.show, self.output_folder, self.interval = show, output_folder, interval
        self.workers = {}
        self.show_boxes = show_boxes
        self.boxes = {}

    def retire(self, key):
        self.boxes.pop(key, None)
        url, process, inbox, stop, request, frames_out = self.workers.pop(key)
        stop.set()
        process.join(timeout=12)
        if process.is_alive():
            process.terminate()
            process.join(timeout=2)
        if process.is_alive():
            process.kill()
            process.join()
        inbox.cancel_join_thread()
        inbox.close()
        frames_out.cancel_join_thread()
        frames_out.close()

    def sync(self, lots):
        wanted = {lot['id']: lot for lot in lots if urlsplit((lot.get('camera_url') or '').strip()).scheme.lower() in ('http', 'https')}
        for key, (url, process, inbox, stop, request, frames_out) in list(self.workers.items()):
            if key not in wanted or url != wanted[key]['camera_url'].strip() or not process.is_alive():
                self.retire(key)
        for key, lot in wanted.items():
            if self.show_boxes:
                lot = dict(lot, _yolo_boxes=self.boxes.get(key, []))
            if key not in self.workers:
                inbox, stop = self.ctx.Queue(maxsize=1), self.ctx.Event()
                request = self.ctx.Value("L", 0)
                frames_out = self.ctx.Queue(maxsize=1)
                process = self.ctx.Process(target=camera_process, args=(lot, inbox, stop, self.quit_all, self.show, self.output_folder, self.interval, request, frames_out, self.show_boxes))
                process.start()
                self.workers[key] = (lot['camera_url'].strip(), process, inbox, stop, request, frames_out)
            else:
                inbox = self.workers[key][2]
                try:
                    inbox.get_nowait()
                except queue.Empty:
                    pass
                try:
                    inbox.put_nowait(lot)
                except queue.Full:
                    pass

    async def display(self):
        while not self.quit_all.is_set():
            await asyncio.sleep(0.1)

    def close(self):
        self.quit_all.set()
        for _, _, _, stop, _, _ in self.workers.values():
            stop.set()
        for key in list(self.workers):
            self.retire(key)


def polygon_pixels(area, frame):
    import numpy as np
    try:
        pts = np.asarray(area.get('video_points') or [], dtype=np.float64)
        if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3 or not np.isfinite(pts).all():
            return None
        h, w = frame.shape[:2]
        # Stored points refer to the entire 16:9 browser panel (object-fit: contain).
        panel_w, panel_h = 16.0, 9.0
        scale = min(panel_w / w, panel_h / h)
        image_w, image_h = w * scale, h * scale
        offset = np.array([(panel_w-image_w)/2, (panel_h-image_h)/2])
        image_pts = (pts * [panel_w, panel_h] - offset) / [image_w, image_h]
        return np.rint(image_pts * [w-1, h-1]).astype(np.int32)
    except (ValueError, TypeError):
        return None


def crop_lot(lot, root, stamp, frame):
    import cv2
    import numpy as np
    areas = lot.get('areas') or []
    if frame is None:
        return
    height, width = frame.shape[:2]
    lot_dir = root / f"lot_{lot['id']}_{safe_name(lot.get('name', 'parking'))}"
    if lot.get('organization_id') is not None:
        lot_dir = root / f"org_{lot['organization_id']}_{safe_name(lot.get('organization_name') or 'organization')}" / lot_dir.name
    saved = 0
    for area in areas:
        pts = area.get('video_points') or []
        if not isinstance(pts, list) or len(pts) < 3:
            continue
        try:
            polygon = polygon_pixels(area, frame)
            if polygon is None:
                continue
            x, y, w, h = cv2.boundingRect(polygon)
            x, y, w, h = (lambda x0, y0, x1, y1: (x0, y0, x1-x0, y1-y0))(max(0, x), max(0, y), min(width, x+w), min(height, y+h))
            if w <= 0 or h <= 0:
                continue
            mask = np.zeros((height, width), dtype=np.uint8)
            cv2.fillPoly(mask, [polygon], 255)
            cut = frame[y:y+h, x:x+w]
            alpha = mask[y:y+h, x:x+w]
            if cut.size == 0 or not alpha.any():
                continue
            # Transparent PNG outside the polygon.
            bgra = cv2.cvtColor(cut, cv2.COLOR_BGR2BGRA)
            bgra[:, :, 3] = alpha
            area_dir = lot_dir / f"area_{area['id']}_{safe_name(area.get('label') or 'space')}"
            area_dir.mkdir(parents=True, exist_ok=True)
            filename = area_dir / f'{stamp}.png'
            if cv2.imwrite(str(filename), bgra):
                saved += 1
        except (ValueError, TypeError, KeyError) as exc:
            print(f"  Area {area.get('id')}: invalid polygon ({exc})", file=sys.stderr)
    print(f"  Lot {lot['id']}: saved {saved} polygon crops")


DEFAULT_WEIGHTS = "yolo26s.pt"


def detect(model, packets, args, classes):
    from shapely.geometry import Polygon, box
    from shapely.prepared import prep
    results = []
    batch_size = args.gpu_batch_size if args.device == 'gpu' else 1
    for start in range(0, len(packets), batch_size):
        batch = packets[start:start+batch_size]
        predictions = model.predict(source=[frame for lot, frame in batch],
            imgsz=args.imgsz, conf=args.confidence, classes=classes,
            device=0 if args.device == 'gpu' else 'cpu', batch=len(batch), verbose=False)
        if len(predictions) != len(batch):
            raise RuntimeError('Unexpected YOLO result count')
        for (lot, frame), prediction in zip(batch, predictions):
            boxes = [] if prediction.boxes is None else prediction.boxes.xyxy.detach().cpu().numpy()
            if args.show_boxes:
                h, w = frame.shape[:2]
                lot['_yolo_boxes'] = [
                    [max(0.0, min(1.0, float(v) / d))
                     for v, d in zip(b, (max(w-1, 1), max(h-1, 1), max(w-1, 1), max(h-1, 1)))]
                    for b in boxes
                ]
            states = {}
            for area in lot.get('areas') or []:
                points = polygon_pixels(area, frame)
                if points is None or area.get('id') is None:
                    continue
                geometry = Polygon(points)
                if not geometry.is_valid:
                    geometry = geometry.buffer(0)
                if geometry.is_empty or geometry.area <= 0:
                    continue
                prepared = prep(geometry)
                occupied = False
                for x1, y1, x2, y2 in boxes:
                    x1, x2 = sorted((float(x1), float(x2)))
                    y1, y2 = sorted((float(y1), float(y2)))
                    denominator = (x2-x1)*(y2-y1)
                    if denominator <= 0:
                        continue
                    detection = box(x1,y1,x2,y2)
                    overlap = detection.intersection(geometry).area / denominator if prepared.intersects(detection) else 0.0
                    if overlap >= args.overlap_threshold:
                        occupied = True
                        break
                states[area['id']] = occupied
            results.append((lot, frame, states))
    return results


async def collect(cameras, lots, generation, timeout):
    pending = {lot['id']: lot for lot in lots if lot['id'] in cameras.workers}
    for key in pending:
        cameras.workers[key][4].value = generation
    packets = []
    deadline = time.monotonic() + timeout
    while pending and time.monotonic() < deadline and not cameras.quit_all.is_set():
        for key, lot in list(pending.items()):
            try:
                gen, stamp, frame = cameras.workers[key][5].get_nowait()
            except queue.Empty:
                continue
            if gen == generation:
                packets.append((lot, frame))
                del pending[key]
        if pending:
            await asyncio.sleep(0.02)
    for key in pending:
        print(f'Lot {key}: no fresh frame; preserving occupancy', file=sys.stderr)
    return packets


async def main():
    parser = argparse.ArgumentParser(description='YOLO occupancy detector for WyoParking')
    parser.add_argument('--base-url', '--url', dest='base_url', default=os.getenv('PARKSCOPE_URL', 'http://127.0.0.1:8000'))
    parser.add_argument('--token', default=os.getenv('PARKSCOPE_TOKEN'))
    parser.add_argument('--interval', '--poll-seconds', type=float, default=3.0)
    parser.add_argument('--output-folder', '--folder', type=Path)
    parser.add_argument('--concurrency', type=int, default=8)
    parser.add_argument('--show-videos', action='store_true')
    parser.add_argument('--show-boxes', action='store_true', help='Show orange YOLO bounding boxes in the existing video windows (implies --show-videos)')
    parser.add_argument('--once', action='store_true', help='Wait for initial frames, perform one inference cycle, then exit')
    parser.add_argument('--overlap-threshold', type=float, default=0.25)
    parser.add_argument('--device', choices=('cpu','gpu'), default='cpu')
    parser.add_argument('--gpu-batch-size', type=int, default=4)
    parser.add_argument('--weights', default=DEFAULT_WEIGHTS)
    parser.add_argument('--imgsz', type=int, default=960)
    parser.add_argument('--confidence', type=float, default=0.25)
    parser.add_argument('--frame-timeout', type=float, default=1.0, help='Maximum seconds to wait for fresh frames per regular cycle')
    parser.add_argument('--startup-timeout', type=float, default=45.0, help='Initial camera connection wait in --once mode')
    args = parser.parse_args()
    if not args.token or min(args.interval,args.concurrency,args.gpu_batch_size,args.imgsz,args.frame_timeout,args.startup_timeout)<=0 or not 0<=args.confidence<=1 or not 0<=args.overlap_threshold<=1:
        parser.error('Token required; sizes and times must be positive; thresholds must be 0..1')
    import torch
    from ultralytics import YOLO
    if args.device == 'gpu' and not torch.cuda.is_available():
        parser.error('CUDA GPU is not available')
    model = YOLO(args.weights)
    names = model.names if isinstance(model.names, dict) else dict(enumerate(model.names))
    classes = [int(i) for i,n in names.items() if str(n).lower() in {'car','bus','truck'}]
    if not classes:
        parser.error('Weights have no car, bus or truck classes')
    cameras = Cameras(args.show_videos or args.show_boxes, None, args.interval, args.show_boxes)
    base = args.base_url.rstrip('/')
    generation = 0
    semaphore = asyncio.Semaphore(args.concurrency)
    async with aiohttp.ClientSession(headers={'Authorization': f'Bearer {args.token}', 'Accept':'application/json'}, timeout=aiohttp.ClientTimeout(total=30)) as session:
        async def update(area, occupied):
            async with semaphore:
                try:
                    await api_json(session,'POST',f"{base}/api/agent/area/{area['id']}/state/",json={'occupied':occupied})
                    area['occupied'] = occupied
                except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as exc:
                    print(f"Area {area['id']}: {exc}",file=sys.stderr)
        try:
            while not cameras.quit_all.is_set():
                start = time.monotonic()
                try:
                    snapshot = await api_json(session,'GET',f'{base}/api/agent/snapshot/')
                    lots = snapshot.get('parking_lots') or []
                    cameras.sync(lots)
                    generation += 1
                    packets = await collect(cameras,lots,generation,args.startup_timeout if args.once else args.frame_timeout)
                    results = await asyncio.to_thread(detect,model,packets,args,classes)
                    if args.show_boxes:
                        for lot, _, _ in results:
                            cameras.boxes[lot['id']] = lot.get('_yolo_boxes', [])
                    await asyncio.gather(*(update(area, states[area['id']]) for lot,frame,states in results for area in lot.get('areas',[]) if area.get('id') in states))
                    cameras.sync(lots)
                    if args.output_folder:
                        stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
                        for lot,frame,states in results:
                            await asyncio.to_thread(crop_lot,lot,args.output_folder,stamp,frame)
                    print(f'Cycle {generation}: {len(results)}/{len(lots)} cameras, {sum(len(states) for _,_,states in results)} spaces, {time.monotonic()-start:.2f}s',flush=True)
                except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as exc:
                    print(f'Cycle error: {exc}',file=sys.stderr)
                    cameras.sync([])
                    if args.once:
                        raise
                if args.once:
                    break
                while not cameras.quit_all.is_set() and time.monotonic()-start < args.interval:
                    await asyncio.sleep(min(0.1,max(0,args.interval-(time.monotonic()-start))))
        finally:
            cameras.close()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print('Stopped.')
