#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import asyncio
import random
import sys
import time
import logging
import os
from telethon import TelegramClient, errors

# ============================================================
#                        日志配置
# ============================================================
LOG_PATH = "/www/wwwlogs/python/TelegramFDL/error.log"
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

logger = logging.getLogger('TelegramFDL')
logger.setLevel(logging.DEBUG)

file_handler = logging.FileHandler(LOG_PATH, encoding='utf-8')
file_handler.setLevel(logging.DEBUG)
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

# ============================================================
#                         配置
# ============================================================
API_ID = 123
API_HASH = "bbb"

PHONE_LIST = [
    "+8618888888888",
    "+8618888888888",
    "+8618888888888",
]

SESSION_PREFIX = "protection_agent"
REQUEST_TIMEOUT = 30
# ============================================================

def print_lock(phone, hours):
    print(f"[锁定] {phone} 账户触发保护限制，需等待 {hours} 小时")
    sys.stdout.flush()

def print_info(msg):
    print(msg)
    sys.stdout.flush()

async def send_code_with_timeout(client, phone):
    try:
        return await asyncio.wait_for(client.send_code_request(phone), timeout=REQUEST_TIMEOUT)
    except asyncio.TimeoutError:
        raise TimeoutError

async def sign_in_with_timeout(client, phone, code, phone_code_hash):
    try:
        return await asyncio.wait_for(client.sign_in(phone, code, phone_code_hash=phone_code_hash), timeout=REQUEST_TIMEOUT)
    except asyncio.TimeoutError:
        raise TimeoutError

async def get_lock_time(phone, client):
    while True:
        try:
            if await client.is_user_authorized():
                await client.log_out()
                logger.info(f"[清理] {phone}")
        except Exception as e:
            logger.debug(f"[清理异常] {phone}: {e}")

        try:
            sent_code = await send_code_with_timeout(client, phone)
            phone_code_hash = sent_code.phone_code_hash
            logger.info(f"[下发] {phone}")
        except TimeoutError:
            logger.error(f"[超时] {phone} 申请验证码超时")
            return None
        except errors.FloodWaitError as e:
            wait = e.seconds
            logger.info(f"[FloodWait-申请] {phone} {wait}s")
            if wait >= 3600:
                unlock = time.time() + wait
                hours = wait // 3600
                print_lock(phone, hours)
                return unlock
            else:
                await asyncio.sleep(wait)
                continue
        except errors.PhoneNumberInvalidError:
            logger.error(f"[无效号码] {phone}")
            return None
        except Exception as e:
            logger.error(f"[申请异常] {phone}: {e}")
            return None

        attempt = 0
        while True:
            fake = f"{random.randint(0, 99999):05d}"
            attempt += 1
            logger.debug(f"[尝试] {phone} #{attempt} -> {fake}")

            try:
                await sign_in_with_timeout(client, phone, fake, phone_code_hash)
                logger.warning(f"[意外登录] {phone}，立即注销")
                await client.log_out()
                break
            except TimeoutError:
                logger.error(f"[超时] {phone} 登录提交超时")
                return None
            except errors.PhoneCodeInvalidError:
                continue
            except errors.PhoneCodeExpiredError:
                logger.info(f"[过期] {phone}，重新申请")
                break
            except errors.FloodWaitError as e:
                wait = e.seconds
                logger.info(f"[FloodWait-登录] {phone} {wait}s")
                if wait >= 3600:
                    unlock = time.time() + wait
                    hours = wait // 3600
                    print_lock(phone, hours)
                    return unlock
                else:
                    await asyncio.sleep(wait)
            except errors.RPCError as e:
                logger.error(f"[RPC错误] {phone}: {e}")
                if "expired" in str(e).lower():
                    break
                if "BANNED" in str(e) or "INVALID" in str(e):
                    return None
                await asyncio.sleep(2)
            except Exception as e:
                logger.error(f"[未知异常] {phone}: {e}")
                await asyncio.sleep(5)

async def wait_and_report(unlock_times):
    if not unlock_times:
        return

    # 找到最晚解锁时间
    max_unlock = max(unlock_times.values())
    now = time.time()

    # 首次输出所有号码剩余小时
    for phone, unlock in unlock_times.items():
        rem = unlock - now
        if rem > 0:
            hours = int(rem // 3600)
            if hours > 0:
                print_lock(phone, hours)

    # 计算需要等待的总秒数
    total_wait = max_unlock - now
    if total_wait < 0:
        total_wait = 0

    # 循环等待，每小时醒来一次输出剩余时间
    while total_wait > 0:
        # 如果剩余等待时间大于1小时，则睡眠1小时
        if total_wait > 3600:
            await asyncio.sleep(3600)
            total_wait -= 3600
            # 更新当前时间并输出剩余小时（所有号码都减去同一小时）
            now = time.time()
            for phone, unlock in unlock_times.items():
                rem = unlock - now
                if rem > 0:
                    hours = int(rem // 3600)
                    if hours > 0:
                        print_lock(phone, hours)
        else:
            # 最后不足1小时，直接睡眠到解锁时刻
            await asyncio.sleep(total_wait)
            total_wait = 0

    # 所有号码已解锁（理论上），输出提示
    logger.info("[全部解锁]")
    print_info("所有号码已解锁，准备开始下一轮...")

async def main():
    print_info("Telegram 反登录...")
    while True:
        unlock_times = {}

        for idx, phone in enumerate(PHONE_LIST):
            session = f"{SESSION_PREFIX}_{idx}_{phone[-4:]}"
            client = TelegramClient(session, API_ID, API_HASH)

            try:
                await client.connect()
                logger.info(f"[连接] {phone}")
            except Exception as e:
                logger.error(f"[连接失败] {phone}: {e}")
                continue

            unlock = await get_lock_time(phone, client)
            await client.disconnect()

            if unlock:
                unlock_times[phone] = unlock
                logger.info(f"[记录] {phone} -> {time.ctime(unlock)}")
            else:
                logger.error(f"[跳过] {phone}")

        if not unlock_times:
            logger.error("无号码触发成功，退出")
            break

        await wait_and_report(unlock_times)
        logger.info("一轮结束，开始下一轮...")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[用户中断] 脚本已停止。")
        sys.stdout.flush()
    except Exception as e:
        print(f"\n[程序崩溃] {e}")
        sys.stdout.flush()