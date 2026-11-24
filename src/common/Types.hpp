#pragma once

#include <chrono>
#include <netinet/in.h>

/**
 * @brief Aggregated statistics computed from observed forward transit delays.
 *
 * These values are used to derive the shifted gamma distribution parameters
 * and to decide whether a direct minimum delay estimate or a full fit is used.
 */
struct Stats {
  double mean;
  double variance;
  double stddev;
  double skewness;
  double packet_separation_avg;
};

/**
 * @brief Parameters for the shifted gamma distribution model.
 *
 * rho and beta control the shape of the gamma distribution, while shift
 * represents the estimated distribution offset and mean preserves the sample
 * mean.
 */
struct GammaParameters {
  double rho;
  double beta;
  double shift;
  double mean;
};

/**
 * @brief Delay between successive probe packets when sending measurement traffic.
 */
constexpr std::chrono::microseconds INTER_PACKET_SEPARATION(10000);  // 30 ms

/**
 * @brief Tolerance used to determine whether packet separation is within ideal timing.
 */
constexpr std::chrono::microseconds IPS_TOLERANCE = (INTER_PACKET_SEPARATION * 11) / 10;

/**
 * @brief Lower bound for standard deviation below which the traffic is considered low variance.
 */
constexpr std::chrono::microseconds M_SEC_LOWERBOUND(1000); // 1 ms

/**
 * @brief Number of packets exchanged during the clock offset estimation run.
 */
constexpr size_t NUM_PACKETS = 5;

constexpr size_t PACKET_PAIRS = 10;

struct PacketHeader {
		uint32_t train_id;
    uint32_t seq_num;
    uint64_t send_timestamp_us; // Sender's timestamp in microseconds
};

const int K_TRAIN_LENGTH = 40;
const int PAYLOAD_SIZE = 1400; 
const int HEADER_SIZE = sizeof(PacketHeader);
const int DATA_SIZE = PAYLOAD_SIZE - HEADER_SIZE;

