cmake_minimum_required(VERSION 3.16)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(sandy-brain-s3)

# An option that writes the chip's eFuses changes a board for good, on its first start, whatever
# board it lands on. The app never has one; only the bootloader of a board prepared for sale does,
# and only scripts/provision_brain.py --seal builds that (sdkconfig.seal).
foreach(option SECURE_BOOT SECURE_FLASH_ENC_ENABLED BOOTLOADER_APP_ANTI_ROLLBACK
               NVS_SEC_KEY_PROTECT_USING_HMAC)
    if(CONFIG_${option} AND NOT SANDY_SEAL)
        message(FATAL_ERROR "CONFIG_${option} writes eFuses, for good. Delete "
                            "firmware/brain-core/sdkconfig and build again")
    endif()
endforeach()
