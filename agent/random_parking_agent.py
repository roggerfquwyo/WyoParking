#!/usr/bin/env python3
"""Simulate WyoParking occupancy and optionally save polygon-masked camera crops.

Requires aiohttp. Image saving additionally requires opencv-python and numpy.
"""
import argparse
import asyncio
import json
import os
import random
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
            'streamlink', '--stdout', url, '720p'
        ], stdout=subprocess.PIPE)
        ffmpeg = subprocess.Popen([
            'ffmpeg', '-loglevel', 'error', '-i', 'pipe:0', '-an',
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


def camera_process(lot, inbox, stop, quit_all, show, output_folder, interval):
    # Each child owns its GUI and decoder; no frames cross process boundaries.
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
    # Disk writes run separately, with at most one pending crop job.
    jobs = queue.Queue(maxsize=1)
    def writer():
        while True:
            job = jobs.get()
            if job is None:
                return
            try:
                crop_lot(*job)
            except Exception as exc:
                print(f'Crop error: {exc}', file=sys.stderr)
    disk = None
    if output_folder is not None:
        disk = threading.Thread(target=writer, daemon=True)
        disk.start()
    next_crop = 0.0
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
    def present(frame):
        nonlocal next_crop
        if not pump():
            return False
        now = time.monotonic()
        if output_folder is not None and now >= next_crop:
            next_crop = now + interval
            try:
                jobs.put_nowait((lot, output_folder, datetime.now().strftime('%Y%m%d_%H%M%S_%f'), frame.copy()))
            except queue.Full:
                pass
        if show:
            display = frame.copy()
            for area in lot.get('areas') or []:
                polygon = polygon_pixels(area, frame)
                if polygon is not None:
                    cv2.polylines(display, [polygon], True, (0,0,255) if area.get('occupied') else (0,255,0), 2)
            cv2.imshow(name, display)
        # Match the working standalone YouTube viewer: sequential frames,
        # no latest-frame dropping, no extra HLS or FPS filters.
        if youtube and not show:
            stop.wait(0.033)
        return pump(33 if youtube else 1)
    try:
        while pump():
            cap = None
            frames = None
            try:
                if youtube:
                    frames = youtube_frames(url, stop, pump)
                    for frame in frames:
                        if not present(frame):
                            break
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
                if frames is not None:
                    frames.close()
                if cap is not None:
                    cap.release()
            until = time.monotonic() + 3
            while pump() and time.monotonic() < until:
                stop.wait(0.05)
    finally:
        if show:
            cv2.destroyAllWindows()
        if disk is not None:
            try:
                jobs.put(None, timeout=2)
                disk.join(timeout=3)
            except queue.Full:
                pass


class Cameras:
    def __init__(self, show, output_folder, interval):
        self.ctx = mp.get_context('spawn')
        self.quit_all = self.ctx.Event()
        self.show, self.output_folder, self.interval = show, output_folder, interval
        self.workers = {}

    def retire(self, key):
        url, process, inbox, stop = self.workers.pop(key)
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

    def sync(self, lots):
        wanted = {lot['id']: lot for lot in lots if urlsplit((lot.get('camera_url') or '').strip()).scheme.lower() in ('http', 'https')}
        for key, (url, process, inbox, stop) in list(self.workers.items()):
            if key not in wanted or url != wanted[key]['camera_url'].strip() or not process.is_alive():
                self.retire(key)
        for key, lot in wanted.items():
            if key not in self.workers:
                inbox, stop = self.ctx.Queue(maxsize=1), self.ctx.Event()
                process = self.ctx.Process(target=camera_process, args=(lot, inbox, stop, self.quit_all, self.show, self.output_folder, self.interval))
                process.start()
                self.workers[key] = (lot['camera_url'].strip(), process, inbox, stop)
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
        for _, _, _, stop in self.workers.values():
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


async def cycle(session, base, output_folder, probability, concurrency, cameras=None):
    snapshot = await api_json(session, 'GET', f'{base}/api/agent/snapshot/')
    lots = snapshot.get('parking_lots') or []
    areas = [(lot, area) for lot in lots for area in (lot.get('areas') or []) if area.get('id') is not None]
    print(f'[{datetime.now().isoformat(timespec="seconds")}] {len(lots)} lots, {len(areas)} spaces')
    semaphore = asyncio.Semaphore(concurrency)

    async def update(lot, area):
        occupied = random.random() < probability
        async with semaphore:
            try:
                await api_json(session, 'POST', f"{base}/api/agent/area/{area['id']}/state/", json={'occupied': occupied})
                area['occupied'] = occupied
                print(f"  Lot {lot['id']} / area {area['id']}: {'occupied' if occupied else 'available'}")
            except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as exc:
                print(f"  Failed updating area {area['id']}: {exc}", file=sys.stderr)

    await asyncio.gather(*(update(lot, area) for lot, area in areas))
    if cameras is not None:
        cameras.sync(lots)


async def main():
    parser = argparse.ArgumentParser(description='Random occupancy simulator for WyoParking')
    parser.add_argument('--base-url', '--url', dest='base_url', default=os.getenv('PARKSCOPE_URL', 'http://127.0.0.1:8080'))
    parser.add_argument('--token', default=os.getenv('PARKSCOPE_TOKEN'), help='Organization or global agent bearer token')
    parser.add_argument('--interval', '--poll-seconds', dest='interval', type=float, default=3.0, help='Seconds between cycles (default: 3)')
    parser.add_argument('--output-folder', '--folder', dest='output_folder', type=Path, help='Save per-area polygon crops here (optional)')
    parser.add_argument('--occupied-probability', type=float, default=0.5, help='Probability each area is occupied (default: 0.5)')
    parser.add_argument('--concurrency', type=int, default=8, help='Maximum concurrent API updates (default: 8)')
    parser.add_argument('--show-videos', action='store_true', help='Show resizable live camera windows; Q or Esc exits')
    parser.add_argument('--once', action='store_true', help='Run a single cycle then exit')
    args = parser.parse_args()
    if args.once and (args.show_videos or args.output_folder):
        parser.error("--once is for API-only simulation; video modes need continuous execution")
    if not args.token:
        parser.error('Provide --token or set PARKSCOPE_TOKEN')
    if args.interval <= 0 or args.concurrency < 1 or not 0 <= args.occupied_probability <= 1:
        parser.error('interval and concurrency must be positive; occupied-probability must be 0..1')
    if args.output_folder or args.show_videos:
        try:
            import cv2, numpy  # noqa: F401
        except ImportError:
            parser.error('Video options require opencv-python and numpy')
    if args.output_folder:
        args.output_folder.mkdir(parents=True, exist_ok=True)
    base = args.base_url.rstrip('/')
    headers = {'Authorization': f'Bearer {args.token}', 'Accept': 'application/json'}
    timeout = aiohttp.ClientTimeout(total=30)
    cameras = Cameras(args.show_videos, args.output_folder, args.interval) if args.show_videos or args.output_folder else None
    async def simulate():
        async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
            while True:
                start = asyncio.get_running_loop().time()
                try:
                    await cycle(session, base, args.output_folder, args.occupied_probability, args.concurrency, cameras)
                except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as exc:
                    print(f'Cycle error: {exc}', file=sys.stderr)
                    if cameras is not None:
                        cameras.sync([])
                if args.once:
                    break
                await asyncio.sleep(max(0, args.interval - (asyncio.get_running_loop().time() - start)))
    tasks = [asyncio.create_task(simulate())]
    if cameras is not None:
        tasks.append(asyncio.create_task(cameras.display()))
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if cameras is not None:
            cameras.close()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print('\nStopped.')
