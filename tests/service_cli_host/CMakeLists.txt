cmake_minimum_required(VERSION 3.25)
project(q4t_service_entry_contracts LANGUAGES CXX)
# This fixture verifies the pinned recovery package dispatcher.
option(Q4T_ENABLE_LEGACY_SERVICE "Test the v28 package entry" ON)
include(../../cmake/ServiceCLI.cmake)
