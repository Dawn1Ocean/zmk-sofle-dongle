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

# OLED timeout is independent of persisted keyboard activity settings.
if(CONFIG_ZMK_DISPLAY AND CONFIG_ZMK_SPLIT_ROLE_CENTRAL)
  target_sources(app PRIVATE ${CMAKE_CURRENT_LIST_DIR}/oled_idle.c)
endif()

if(CONFIG_ZMK_STUDIO AND CONFIG_ZMK_SPLIT_ROLE_CENTRAL)
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  execute_process(COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/patch_rpc_warnings.py" "${APPLICATION_SOURCE_DIR}" RESULT_VARIABLE rpc_patch_result)
  if(NOT rpc_patch_result EQUAL 0)
    message(FATAL_ERROR "Cornix RPC patch context changed; review pinned dependencies.")
  endif()
endif()
