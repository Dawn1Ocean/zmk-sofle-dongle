# Apply only to split centrals. All modifications remain in this config repo.
if(CONFIG_ZMK_SPLIT AND CONFIG_ZMK_SPLIT_ROLE_CENTRAL AND CONFIG_ZMK_BLE)
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  execute_process(
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_split_central.py"
            "${APPLICATION_SOURCE_DIR}/src/split/bluetooth/central.c"
    RESULT_VARIABLE patch_result
  )
  if(NOT patch_result EQUAL 0)
    message(FATAL_ERROR "Cornix BLE patch failed; review the pinned ZMK revision.")
  endif()
endif()

# Pause the dedicated display tick when the independent OLED timer blanks it.
if(CONFIG_ZMK_DISPLAY AND CONFIG_ZMK_SPLIT_ROLE_CENTRAL)
  zephyr_include_directories(${CMAKE_CURRENT_LIST_DIR}/include)
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  execute_process(
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_display_pause.py"
            "${APPLICATION_SOURCE_DIR}/src/display/main.c"
    RESULT_VARIABLE display_pause_patch_result
  )
  if(NOT display_pause_patch_result EQUAL 0)
    message(FATAL_ERROR "Cornix display pause patch failed; review the pinned display core.")
  endif()
  target_sources(app PRIVATE ${CMAKE_CURRENT_LIST_DIR}/oled_idle.c)
  if(CONFIG_CORNIX_OLED_SHIFT)
    execute_process(
      COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_oled_layout.py"
              "${APPLICATION_SOURCE_DIR}/../../zmk-dongle-display/boards/shields/dongle_display/custom_status_screen.c"
      RESULT_VARIABLE oled_layout_patch_result
    )
    if(NOT oled_layout_patch_result EQUAL 0)
      message(FATAL_ERROR "Cornix OLED layout patch failed; review the pinned display layout.")
    endif()
    target_sources(app PRIVATE ${CMAKE_CURRENT_LIST_DIR}/oled_shift.c)
  endif()
endif()

# The Cornix status strip is SPI3's only user. Suspend it with the LED rail so
# nrfx performs the nRF52840 anomaly 195 cleanup after the last indicator frame.
# A successful battery sample also updates the strip's private validity cache.
if(CONFIG_RGBLED_WIDGET_WS2812 AND CONFIG_ZMK_SPLIT AND
   NOT CONFIG_ZMK_SPLIT_ROLE_CENTRAL AND
   (CONFIG_BOARD_CORNIX_PH_LEFT OR CONFIG_BOARD_CORNIX_RIGHT))
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  execute_process(
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_rgbled_spi_pm.py"
            "${APPLICATION_SOURCE_DIR}/../../zmk-rgbled-widget/src/widget.c"
            "${APPLICATION_SOURCE_DIR}/src/battery.c"
    RESULT_VARIABLE rgbled_spi_pm_patch_result
  )
  if(NOT rgbled_spi_pm_patch_result EQUAL 0)
    message(FATAL_ERROR "Cornix RGB power/battery patch failed; review the pinned LED/core sources.")
  endif()
endif()

# Studio can reorder layers; the OLED name API requires a stable layer ID.
if(CONFIG_ZMK_DONGLE_DISPLAY_LAYER AND CONFIG_ZMK_SPLIT_ROLE_CENTRAL)
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  execute_process(
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_dongle_layer_order.py"
            "${APPLICATION_SOURCE_DIR}/../../zmk-dongle-display/boards/shields/dongle_display/widgets/layer_status.c"
    RESULT_VARIABLE layer_patch_result
  )
  if(NOT layer_patch_result EQUAL 0)
    message(FATAL_ERROR "Cornix OLED layer patch context changed; review the pinned display module.")
  endif()
endif()

if(CONFIG_ZMK_STUDIO AND CONFIG_ZMK_SPLIT_ROLE_CENTRAL)
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  execute_process(COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_rpc_warnings.py" "${APPLICATION_SOURCE_DIR}" RESULT_VARIABLE rpc_patch_result)
  if(NOT rpc_patch_result EQUAL 0)
    message(FATAL_ERROR "Cornix RPC patch context changed; review pinned dependencies.")
  endif()
endif()

# Explicit half identity uses the existing relay transport. Only the Central
# collects measured BAS values and owns the OLED widget.
if(CONFIG_CORNIX_HALF_STATUS)
  zephyr_include_directories(${CMAKE_CURRENT_LIST_DIR}/include)
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  execute_process(
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_battery_initial_sample.py"
            "${APPLICATION_SOURCE_DIR}/src/battery.c"
    RESULT_VARIABLE battery_initial_sample_patch_result
  )
  if(NOT battery_initial_sample_patch_result EQUAL 0)
    message(FATAL_ERROR "Battery initial-sample patch failed; review the pinned ZMK battery source.")
  endif()
  target_sources(app PRIVATE ${CMAKE_CURRENT_LIST_DIR}/cornix_half_status.c)
  if(CONFIG_ZMK_SPLIT_ROLE_CENTRAL)
    target_sources(app PRIVATE ${CMAKE_CURRENT_LIST_DIR}/cornix_half_state.c)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    execute_process(
      COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_half_status.py"
              "${APPLICATION_SOURCE_DIR}/src/split/bluetooth/central.c"
              "${APPLICATION_SOURCE_DIR}/../../zmk-dongle-display/boards/shields/dongle_display/widgets/battery_status.c"
      RESULT_VARIABLE half_status_patch_result
    )
    if(NOT half_status_patch_result EQUAL 0)
      message(FATAL_ERROR "Cornix half-status patch failed; review the pinned core/display modules.")
    endif()
  endif()
endif()
