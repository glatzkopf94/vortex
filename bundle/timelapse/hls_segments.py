"""Generate per-run HLS media names for Vortex-generated channel outputs."""
import re

CHANNEL = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
DISK = re.compile(r"/" + CHANNEL + r"/(?:(?:fallback|output_\d+(?:_hevc_\d+)?)/)?%Y%m%d/%s\.(ts|mp4)$")
MEMORY = re.compile(r"/" + CHANNEL + r"(?:_output_\d+(?:_(?:h264|hevc_\d+))?)?_(%0?\d*d)\.(ts|mp4)$")
TEE_NAME = re.compile(r"(?<=hls_segment_filename=)(.*?)(?=:[a-z_][a-z_0-9]*=|$)")
TEE_FLAGS = re.compile(r"(?<=hls_flags=)([a-zA-Z0-9_+]+)")


def filename(name, token):
    if DISK.search(name):
        return name.replace("/%s.", f"/%s-{token}-%%d."), True
    match = MEMORY.search(name)
    if match:
        i = match.start(1)
        return name[:i] + token + "-" + name[i:], False
    return name, False


def flags(value):
    flag = "second_level_segment_index"
    return value if flag in value.split("+") else value + "+" + flag


def tee(match, token):
    options = match[1]
    if not re.search(r"(?:^|:)f=hls(?:$|:)", options):
        return match[0]
    entry = TEE_NAME.search(options)
    if not entry:
        return match[0]
    name, disk = filename(entry[0], token)
    if disk and (":strftime=1:" not in ":" + options + ":" or not TEE_FLAGS.search(options)):
        return match[0]
    options = options[:entry.start()] + name + options[entry.end():]
    if disk:
        options = TEE_FLAGS.sub(lambda m: flags(m[0]), options, count=1)
    return "[" + options + "]"


def transform(args, token):
    result = list(args)
    # Vortex creates one FFmpeg output per process, with multiple destinations
    # inside a tee URL when RTMP/SRT publication is enabled.
    if args.count("-hls_segment_filename") == 1:
        k = args.index("-hls_segment_filename") + 1
        name, disk = filename(args[k], token)
        if disk:
            options = dict(zip(args, args[1:]))
            if options.get("-strftime") != "1" or "-hls_flags" not in options:
                return result
            j = args.index("-hls_flags") + 1
            result[j] = flags(args[j])
        result[k] = name
    for i, value in enumerate(args):
        if value.startswith("[") and "hls_segment_filename=" in value:
            result[i] = re.sub(r"\[([^\]]+)\]", lambda m: tee(m, token), value)
    return result
