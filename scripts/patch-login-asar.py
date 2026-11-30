"""云枢客户端登录页面参数修补工具

移除 Electron 主进程跳转到企业代码页时拼接的失效 Linux 参数
并在启动读取客户端状态后同步刷新内存中的企业代码缓存

@author ajie
"""

import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import sys


PARAM_TARGET = (
    ',_.searchParams.append("osType",w),"linux"===w&&('
    '_.searchParams.append("linux_device_id",n),'
    '_.searchParams.append("linux_state","__any__"));'
)
PARAM_REPLACEMENT = ';'
CORP_TARGET = 'n&&S.set("yunshuCorpcode",n)'
CORP_REPLACEMENT = 'n&&(S.set("yunshuCorpcode",n),K=n,_.searchParams.set("corp_code",n))'
TARGET_ENTRY_PATH = 'dist/main/main.js'
DEFAULT_BLOCK_SIZE = 4 * 1024 * 1024


def build_integrity(payload, block_size=DEFAULT_BLOCK_SIZE):
    """计算 ASAR 文件条目的 SHA256 校验信息

    @param payload 文件二进制内容
    @param block_size 分块校验大小 单位为字节
    @return 包含总摘要与分块摘要的校验字典
    """
    digest = hashlib.sha256(payload).hexdigest()
    blocks = [
        hashlib.sha256(payload[i:i + block_size]).hexdigest()
        for i in range(0, len(payload), block_size)
    ] or [digest]
    return {
        'algorithm': 'SHA256',
        'hash': digest,
        'blockSize': block_size,
        'blocks': blocks,
    }


def collect_packed_entries(node, prefix=''):
    """收集 ASAR 索引树中所有已打包文件条目

    @param node 当前目录或文件节点
    @param prefix 当前节点的相对路径前缀
    @return 包含相对路径与条目字典的列表
    """
    entries = []
    for name, child in node.get('files', {}).items():
        rel_path = f'{prefix}/{name}' if prefix else name
        if 'files' in child:
            entries.extend(collect_packed_entries(child, rel_path))
        elif not child.get('unpacked') and 'offset' in child:
            entries.append((rel_path, child))
    return entries


def patch_main_js(source_bytes):
    """修补主进程脚本中的企业代码同步与登录跳转参数

    @param source_bytes 原始 main.js 字节内容
    @return 修补后的字节内容及原始与修补后的摘要元组
    @throws SystemExit 预期代码片段数量不唯一时退出构建
    """
    text = source_bytes.decode('utf-8')
    if text.count(PARAM_TARGET) != 1 or text.count(CORP_TARGET) != 1:
        raise SystemExit(
            f'Unexpected login logic in {TARGET_ENTRY_PATH}; review this DEB'
        )
    patched_text = text.replace(PARAM_TARGET, PARAM_REPLACEMENT, 1)
    patched_text = patched_text.replace(CORP_TARGET, CORP_REPLACEMENT, 1)
    patched_bytes = patched_text.encode('utf-8')
    return (
        patched_bytes,
        hashlib.sha256(source_bytes).hexdigest(),
        hashlib.sha256(patched_bytes).hexdigest(),
    )


def copy_range(src, dst, size):
    """从输入流按固定长度复制到输出流

    @param src 源文件对象
    @param dst 目标文件对象
    @param size 需要复制的字节数
    """
    remaining = size
    while remaining > 0:
        chunk = src.read(min(1024 * 1024, remaining))
        if not chunk:
            raise EOFError('Unexpected EOF while copying ASAR payload')
        dst.write(chunk)
        remaining -= len(chunk)


def patch_asar(asar_path, record_dir=None):
    """修补指定 app.asar 并重算索引偏移与校验信息

    @param asar_path app.asar 文件路径
    @param record_dir 审计记录输出目录 可为空
    @return 写入审计目录的摘要信息列表
    @throws SystemExit ASAR 文件头格式异常时退出构建
    """
    original_mode = stat.S_IMODE(asar_path.stat().st_mode)
    with asar_path.open('rb') as src:
        magic, header_size, _, str_len = struct.unpack('<4I', src.read(16))
        if magic != 4:
            raise SystemExit(f'Unsupported ASAR header magic {magic} in {asar_path}')
        header = json.loads(src.read(str_len).decode('utf-8'))
        data_offset = 8 + header_size

        packed = collect_packed_entries(header)
        packed.sort(key=lambda item: int(item[1]['offset']))
        target_pair = next((item for item in packed if item[0] == TARGET_ENTRY_PATH), None)
        if target_pair is None:
            raise SystemExit(f'Missing {TARGET_ENTRY_PATH} in {asar_path}')

        _, target_entry = target_pair
        src.seek(data_offset + int(target_entry['offset']))
        original_main = src.read(int(target_entry['size']))
        patched_main, orig_main_sha, new_main_sha = patch_main_js(original_main)

        old_layout = [(path, entry, int(entry['offset']), int(entry['size'])) for path, entry in packed]
        block_size = target_entry.get('integrity', {}).get('blockSize', DEFAULT_BLOCK_SIZE)
        target_entry['size'] = len(patched_main)
        target_entry['integrity'] = build_integrity(patched_main, block_size)

        next_offset = 0
        for path, entry, _, _ in old_layout:
            entry['offset'] = str(next_offset)
            next_offset += int(entry['size'])

        header_bytes = json.dumps(header, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        pad_len = (-len(header_bytes)) % 4
        padded_len = len(header_bytes) + pad_len
        pickle_header = struct.pack('<4I', 4, padded_len + 8, padded_len + 4, len(header_bytes))

        tmp_path = asar_path.with_suffix('.asar.tmp')
        with tmp_path.open('wb') as dst:
            dst.write(pickle_header)
            dst.write(header_bytes)
            dst.write(b'\x00' * pad_len)
            for path, _, old_offset, old_size in old_layout:
                if path == TARGET_ENTRY_PATH:
                    dst.write(patched_main)
                else:
                    src.seek(data_offset + old_offset)
                    copy_range(src, dst, old_size)
        os.chmod(tmp_path, original_mode)

    os.replace(tmp_path, asar_path)
    summary = [
        f'asar={asar_path}',
        f'entry={TARGET_ENTRY_PATH}',
        f'original_main_sha256={orig_main_sha}',
        f'patched_main_sha256={new_main_sha}',
        f'patched_asar_sha256={hashlib.sha256(asar_path.read_bytes()).hexdigest()}',
    ]
    if record_dir is not None:
        record_dir.mkdir(parents=True, exist_ok=True)
        (record_dir / 'login-asar-patch.txt').write_text('\n'.join(summary) + '\n', encoding='utf-8')
    return summary


def main():
    """命令行入口

    @return 进程退出码
    """
    asar_path = Path(
        sys.argv[1] if len(sys.argv) > 1 else '/opt/apps/yunshu/files/resources/app.asar'
    )
    record_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    for line in patch_asar(asar_path, record_dir):
        print(line)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
