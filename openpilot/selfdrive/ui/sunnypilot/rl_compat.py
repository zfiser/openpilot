"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Stand-ins for the raylib calls that raylib_nb (the UI's raylib binding since openpilot 1.0) doesn't bind:
draw_triangle, draw_circle_lines and export_image.
"""
import struct
import zlib

import raylib_nb as rl

PIXELFORMAT_R8G8B8A8 = 7  # PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, what load_image_from_screen gives


def draw_triangle(a: rl.Vector2, b: rl.Vector2, c: rl.Vector2, color: rl.Color) -> None:
  rl.draw_triangle_fan([a, b, c], 3, color)


def draw_circle_lines(x: int, y: int, radius: float, color: rl.Color) -> None:
  """A 1 px circle outline, as rl.draw_circle_lines drew it."""
  rl.draw_ring(rl.Vector2(x, y), max(radius - 1.0, 0.0), radius, 0.0, 360.0, max(24, int(radius)), color)


def write_png(path: str, width: int, height: int, rgba: bytes) -> None:
  """Write 8-bit RGBA pixels (rows top to bottom) as a PNG file, with only the standard library."""
  stride = width * 4
  raw = b"".join(b"\x00" + rgba[y * stride:(y + 1) * stride] for y in range(height))  # filter type 0 on every row

  def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)

  with open(path, "wb") as f:
    f.write(b"\x89PNG\r\n\x1a\n")
    f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)))
    f.write(chunk(b"IDAT", zlib.compress(raw, 6)))
    f.write(chunk(b"IEND", b""))


def export_image(image, path: str) -> bool:
  """Save an RGBA rl.Image as a PNG. False when it isn't 8-bit RGBA or can't be written."""
  if image.format != PIXELFORMAT_R8G8B8A8:
    return False
  size = image.width * image.height * 4
  data = image.to_bytes(size)
  if len(data) < size:
    return False
  try:
    write_png(path, image.width, image.height, data)
  except OSError:
    return False
  return True
