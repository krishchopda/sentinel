cmake_minimum_required(VERSION 3.16)
project(sentinel_engine CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
add_compile_options(-Wall -Wextra -Wpedantic)

add_library(order_book src/order_book.cpp src/reference_book.cpp)
target_include_directories(order_book PUBLIC include)

add_executable(test_order_book tests/test_order_book.cpp)
target_link_libraries(test_order_book order_book)

add_executable(bench bench/bench.cpp)
target_link_libraries(bench order_book)

enable_testing()
add_test(NAME order_book COMMAND test_order_book)
