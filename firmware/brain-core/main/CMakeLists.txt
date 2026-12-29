idf_component_register(
    SRCS
        "sandy_main.c"
        "sandy_wifi.c"
        "sandy_provision.c"
        "sandy_nvs.c"
        "sandy_identity.c"
        "sandy_servo.c"
        "sandy_buzzer.c"
        "sandy_motors.c"
        "sandy_touch.c"
        "sandy_mic.c"
        "sandy_range.c"
        "sandy_range_rules.c"
        "sandy_link.c"
        "sandy_commands.c"
        "sandy_ota.c"
        "sandy_ota_rules.c"
        "sandy_net_busy.c"
        "sandy_reach.c"
        "sandy_clock.c"
        "sandy_face.c"
        "sandy_face_lcd.c"
        "sandy_face_look.c"
        "sandy_face_focus.c"
        "sandy_face_lines.c"
        "sandy_face_moves.c"
        "sandy_face_life.c"
        "sandy_face_build.c"
        "sandy_face_switch.c"
        # The new look: the Sandy who lives inside the screen.
        "sandy_home.c"
        "sandy_home_rig.c"
        "sandy_home_paint.c"
        "sandy_home_body.c"
        "sandy_home_shapes.c"
        "sandy_home_face.c"
        "sandy_home_signs.c"
        "sandy_home_held.c"
        "sandy_voice.c"
        "sandy_voice_key.c"
        "sandy_voice_ref.c"
        "sandy_voice_radio.c"
        "sandy_voice_frames.c"
        "sandy_voice_ws.c"
        "sandy_voice_tx.c"
        "sandy_voice_spk.c"
        "sandy_voice_mic.c"
        "sandy_voice_hear.c"
        "sandy_ws_tls.c"
        "sandy_spktest.c"
        "sandy_remote.c"
        "sandy_echo_probe.c"
        "sandy_ir.c"
        "sandy_led.c"
        "sandy_status.c"
        "sandy_say_rules.c"
        "sandy_rx_rules.c"
        "sandy_clips.c"
        "sandy_health.c"
        "sandy_events.c"
        "sandy_audio_ctl.c"
        "sandy_screen.c"
        "sandy_mini_face.c"
        "sandy_screen_text.c"
        "sandy_screen_bidi.c"
        # Generated Arabic fonts (fonts/README.md), listed explicitly, not globbed.
        "fonts/sandy_font_ar_24.c"
        "fonts/sandy_font_ar_32.c"
        "fonts/sandy_font_digits_64.c"
    INCLUDE_DIRS
        "include"
        "."
    # The public half of the release-signing key (scripts/firmware_keygen.py).
    EMBED_TXTFILES
        "fw_pubkey.pem"
    # The still picture of her room (tools/home_room.py).
    EMBED_FILES
        "home/room.bin"
    REQUIRES
        esp_wifi
        espcoredump
        esp_event
        nvs_flash
        efuse
        esp_security
        driver
        esp_driver_i2s
        esp_driver_gpio
        esp_driver_ledc
        esp_driver_rmt
        esp_driver_spi
        esp_http_client
        esp_http_server
        esp_netif
        esp_timer
        log
        freertos
        app_update
        esp_adc
        esp_system
        esp_lcd
        lvgl
        esp_websocket_client
        tcp_transport
        esp-tls
        mbedtls
        esp-sr
        cjson
)

# Her spoken status lines, made by scripts/make_status_clips.py. Without the pack (or with an
# empty one) the build goes on and she shows each status without saying it. The folder is a
# configure dependency, so a pack added later is picked up by the next build.
set(status_clips "${CMAKE_CURRENT_LIST_DIR}/clips/status_clips.bin")
set(status_clips_size 0)
if(EXISTS "${status_clips}")
    file(SIZE "${status_clips}" status_clips_size)
endif()
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_CURRENT_LIST_DIR}/clips")
if(status_clips_size GREATER 0)
    target_add_binary_data(${COMPONENT_LIB} "${status_clips}" BINARY)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE SANDY_STATUS_CLIPS=1)
    message(STATUS "Sandy brain: status clips embedded (${status_clips_size} bytes)")
else()
    message(STATUS "Sandy brain: no status clips (main/clips/status_clips.bin), she will not say them")
endif()

# How the new look moves: the app's own table of poses, turned into C (tools/home_poses.py).
set(home_poses "${CMAKE_CURRENT_LIST_DIR}/../../../ios/SandyApp/Resources/sandy_poses.json")
set(home_maker "${CMAKE_CURRENT_LIST_DIR}/../tools/home_poses.py")
set(home_out "${CMAKE_CURRENT_BINARY_DIR}/home")
set(home_made "${home_out}/sandy_home_names.h" "${home_out}/sandy_home_tables.inc")
idf_build_get_property(python PYTHON)
file(MAKE_DIRECTORY "${home_out}")
add_custom_command(OUTPUT ${home_made}
    COMMAND ${python} "${home_maker}" "${home_poses}" "${home_out}"
    DEPENDS "${home_maker}" "${home_poses}"
    VERBATIM)
add_custom_target(home_poses DEPENDS ${home_made})
add_dependencies(${COMPONENT_LIB} home_poses)
target_include_directories(${COMPONENT_LIB} PRIVATE "${home_out}")
# Painting is most of what this core does while she is on: built for speed, whatever the rest is.
set_source_files_properties(sandy_home_rig.c sandy_home_paint.c sandy_home_body.c
    sandy_home_shapes.c sandy_home_face.c sandy_home_signs.c sandy_home_held.c
    PROPERTIES COMPILE_OPTIONS "-O2")

# sandy_ws_tls.c puts a lock around the TLS transport's own calls: their table is in
# tcp_transport's private header.
idf_component_get_property(tcp_transport_dir tcp_transport COMPONENT_DIR)
target_include_directories(${COMPONENT_LIB} PRIVATE "${tcp_transport_dir}/private_include")

# LVGL lays out each line of text through sandy_screen_bidi.c, which keeps 7:45 in its order.
target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=_lv_bidi_process_paragraph"
                      "-u __wrap__lv_bidi_process_paragraph")

# The sale build is the default: no LAN upload or log server (ENABLE_REMOTE), and the
# placeholder secrets.example.h, never a robot's own secrets.h. The owner's dev build is
# opt-in, in its own folder, and its LAN upload takes only signed images:
#   idf.py -B build-dev -DSANDY_DEV=1 build
# -DSANDY_RETAIL=1 (publish_firmware.py's build-retail) forces the sale build either way.
# -DSANDY_ECHO_PROBE=1 adds the echo probe to a dev build (scripts/echo_probe.py): with it,
# anyone on the LAN can record the room and open a call, so it is for the bench only.
if(SANDY_DEV AND NOT SANDY_RETAIL)
    if(SANDY_ECHO_PROBE)
        message(STATUS "Sandy brain: echo probe on (anyone on the LAN can record the room)")
        target_compile_definitions(${COMPONENT_LIB} PRIVATE SANDY_ECHO_PROBE=1)
    endif()
    if(SANDY_NO_SECRETS)
        # The owner's dev build sent through the server (publish_firmware.py --dev-to): the
        # image can be fetched by anyone, so it carries the placeholder, not secrets.h.
        message(STATUS "Sandy brain: DEV build without secrets (signed LAN upload, LAN log)")
        target_compile_definitions(${COMPONENT_LIB} PRIVATE SANDY_NO_SECRETS=1)
    else()
        message(STATUS "Sandy brain: DEV build (signed LAN upload, LAN log, main/secrets.h)")
    endif()
else()
    target_compile_definitions(${COMPONENT_LIB} PRIVATE SANDY_RETAIL=1)
endif()
