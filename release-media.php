<?php
// Serves the gallery's release covers and trailer previews.
// tools/release_media.py uploads them by FTP to a folder beside public_html
// (domains/electrasantiago.com/release-media), so a deploy of the site never wipes them.
// .htaccess sends /media/covers/<id>.jpg and /media/trailers/<id>.mp4 here.
$kind = $_GET['k'] ?? '';
$name = $_GET['f'] ?? '';
$types = ['covers' => ['jpg', 'image/jpeg'], 'trailers' => ['mp4', 'video/mp4']];
if (!isset($types[$kind]) || !preg_match('/^[0-9a-f]{32}\.' . $types[$kind][0] . '$/', $name)) {
    http_response_code(404); exit;
}
$path = dirname(__DIR__) . '/release-media/' . $kind . '/' . $name;
if (!is_file($path)) { http_response_code(404); exit; }

$size = filesize($path);
$start = 0; $end = $size - 1;
header('Content-Type: ' . $types[$kind][1]);
header('Accept-Ranges: bytes');
header('Cache-Control: public, max-age=604800');
header('Last-Modified: ' . gmdate('D, d M Y H:i:s', filemtime($path)) . ' GMT');
if (isset($_SERVER['HTTP_RANGE']) && preg_match('/bytes=(\d*)-(\d*)/', $_SERVER['HTTP_RANGE'], $m)) {
    if ($m[1] === '' && $m[2] !== '') { $start = max(0, $size - (int)$m[2]); }
    else { $start = (int)$m[1]; if ($m[2] !== '') $end = min((int)$m[2], $size - 1); }
    if ($start > $end || $start >= $size) {
        http_response_code(416); header("Content-Range: bytes */$size"); exit;
    }
    http_response_code(206);
    header("Content-Range: bytes $start-$end/$size");
}
header('Content-Length: ' . ($end - $start + 1));
if ($_SERVER['REQUEST_METHOD'] === 'HEAD') exit;
$fp = fopen($path, 'rb');
fseek($fp, $start);
$left = $end - $start + 1;
while ($left > 0 && !feof($fp)) {
    $chunk = fread($fp, min(65536, $left));
    echo $chunk; $left -= strlen($chunk);
}
fclose($fp);
