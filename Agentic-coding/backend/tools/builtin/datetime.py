from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from pydantic import BaseModel, Field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


class DateTimeParams(BaseModel):
    operation: str = Field(
        ...,
        description="Operation to perform: 'get_time', 'convert_timezone', 'format', 'parse', 'difference'. "
        "get_time: returns current time. "
        "convert_timezone: converts time between timezones. "
        "format: formats a datetime to string. "
        "parse: parses a string to datetime. "
        "difference: calculates difference between two datetimes.",
    )
    timezone: str | None = Field(
        None,
        description="Timezone (e.g., 'Asia/Kolkata', 'UTC', 'America/New_York'). Defaults to system timezone.",
    )
    datetime_str: str | None = Field(
        None,
        description="Datetime string for operations that require it (convert_timezone, format, parse, difference).",
    )
    target_timezone: str | None = Field(
        None,
        description="Target timezone for 'convert_timezone' operation.",
    )
    format_str: str | None = Field(
        None,
        description="Format string for 'format' operation (e.g., '%Y-%m-%d %H:%M:%S'). Defaults to '%Y-%m-%d %H:%M:%S'.",
    )
    datetime_str2: str | None = Field(
        None,
        description="Second datetime string for 'difference' operation.",
    )
    datetime_format: str | None = Field(
        None,
        description="Format of the input datetime_str for 'parse' or 'difference' operations. "
        "Common formats: '%Y-%m-%d %H:%M:%S', '%Y-%m-%d', '%d/%m/%Y %H:%M'.",
    )


class DateTimeTool(Tool):
    name = "datetime"
    description = "Get current date/time, convert between timezones, format/parse dates, and calculate differences between datetimes"
    kind = ToolKind.READ
    schema = DateTimeParams

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = DateTimeParams(**invocation.params)

        # Determine timezone
        tz = ZoneInfo(params.timezone) if params.timezone else None

        try:
            if params.operation == "get_time":
                now = datetime.now(tz)
                return ToolResult.success_result(
                    f"Current time: {now.strftime('%Y-%m-%d %H:%M:%S %Z')}",
                    metadata={"datetime": now.isoformat()},
                )

            elif params.operation == "convert_timezone":
                if not params.datetime_str or not params.target_timezone:
                    return ToolResult.error_result(
                        "datetime_str and target_timezone are required for 'convert_timezone' operation"
                    )

                dt_format = params.datetime_format or "%Y-%m-%d %H:%M:%S"
                dt = datetime.strptime(params.datetime_str, dt_format)

                source_tz = ZoneInfo(params.timezone) if params.timezone else ZoneInfo("UTC")
                dt = dt.replace(tzinfo=source_tz)

                target_tz = ZoneInfo(params.target_timezone)
                converted = dt.astimezone(target_tz)

                return ToolResult.success_result(
                    f"Converted time: {converted.strftime('%Y-%m-%d %H:%M:%S %Z')}",
                    metadata={
                        "original": dt.isoformat(),
                        "converted": converted.isoformat(),
                    },
                )

            elif params.operation == "format":
                if not params.datetime_str:
                    return ToolResult.error_result(
                        "datetime_str is required for 'format' operation"
                    )

                dt_format = params.datetime_format or "%Y-%m-%d %H:%M:%S"
                dt = datetime.strptime(params.datetime_str, dt_format)

                fmt = params.format_str or "%Y-%m-%d %H:%M:%S"
                formatted = dt.strftime(fmt)

                return ToolResult.success_result(
                    f"Formatted time: {formatted}",
                    metadata={"formatted": formatted},
                )

            elif params.operation == "parse":
                if not params.datetime_str:
                    return ToolResult.error_result(
                        "datetime_str is required for 'parse' operation"
                    )

                fmt = params.datetime_format or "%Y-%m-%d %H:%M:%S"
                dt = datetime.strptime(params.datetime_str, fmt)

                tz_str = f" {tz}" if tz else " UTC"
                return ToolResult.success_result(
                    f"Parsed datetime: {dt.strftime('%Y-%m-%d %H:%M:%S')}{tz_str}",
                    metadata={"parsed": dt.isoformat()},
                )

            elif params.operation == "difference":
                if not params.datetime_str or not params.datetime_str2:
                    return ToolResult.error_result(
                        "datetime_str and datetime_str2 are required for 'difference' operation"
                    )

                dt_format = params.datetime_format or "%Y-%m-%d %H:%M:%S"
                dt1 = datetime.strptime(params.datetime_str, dt_format)
                dt2 = datetime.strptime(params.datetime_str2, dt_format)

                diff = dt2 - dt1
                total_seconds = int(diff.total_seconds())

                days = abs(total_seconds) // 86400
                hours = (abs(total_seconds) % 86400) // 3600
                minutes = (abs(total_seconds) % 3600) // 60
                seconds = abs(total_seconds) % 60

                direction = "after" if total_seconds >= 0 else "before"
                result = f"Difference: {days}d {hours}h {minutes}m {seconds}s ({direction})"

                return ToolResult.success_result(
                    result,
                    metadata={
                        "difference_seconds": total_seconds,
                        "days": days,
                        "hours": hours,
                        "minutes": minutes,
                        "seconds": seconds,
                    },
                )

            else:
                return ToolResult.error_result(
                    f"Unknown operation: {params.operation}. "
                    f"Valid operations: get_time, convert_timezone, format, parse, difference"
                )

        except ValueError as e:
            return ToolResult.error_result(
                f"Invalid datetime format: {e}",
                metadata={"datetime_str": params.datetime_str},
            )
        except Exception as e:
            return ToolResult.error_result(
                f"Error: {str(e)}",
            )
