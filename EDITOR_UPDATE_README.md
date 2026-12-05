# Version 7: browser camera playback and world parking map

Run `python manage.py migrate` before starting the application. Existing data is retained. Old map zooms were not stored; open each editor, adjust the map and click Save changes. Old RTSP URLs must be replaced with HTTP(S) camera or YouTube URLs before saving.

Camera preview runs directly in the browser, without a Django video relay. YouTube embeds use muted autoplay and disabled interaction. YouTube must permit embedding; HTTP cameras may be blocked on HTTPS deployments. Native HLS support varies by browser. The optional Python crop agent still needs OpenCV for direct camera URLs and cannot capture YouTube iframe pixels.

World map is available at /world/. It shows approved active organizations with geographic coordinates, then parking areas, then parking-space polygons. Gray means no configured spaces. The public endpoint omits camera URLs and refreshes every five seconds. The saved map center and zoom are reused in both public views; different viewport sizes can show different extents at the same scale.
